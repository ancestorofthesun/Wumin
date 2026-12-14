//! The Python engine as Wumin's sidecar.
//!
//! * Started on a background thread right after the window opens, so the UI is never blocked.
//! * Wumin creates the API token and hands it over in an environment variable; the engine answers with one JSON
//!   "ready" line on stdout carrying the port. Nothing is read from disk.
//! * `--parent-pid` makes the engine stop by itself if Wumin disappears; on a normal exit Wumin asks it to shut
//!   down over the API, waits, and only then kills it.
//! * No console window is ever shown (CREATE_NO_WINDOW). Engine output goes to a log file, not to the screen.

use serde::Serialize;
use std::collections::VecDeque;
use std::fs::{File, OpenOptions};
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};
use tauri::{AppHandle, Emitter, Manager};

pub const STATE_EVENT: &str = "engine://state";
const READY_TIMEOUT: Duration = Duration::from_secs(90);
const SHUTDOWN_WAIT: Duration = Duration::from_secs(6);
#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

#[derive(Serialize, Clone, Debug, Default, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct EngineSnapshot {
    /// "starting" | "ready" | "failed" | "stopped"
    pub status: String,
    pub url: Option<String>,
    pub port: Option<u16>,
    pub token: Option<String>,
    pub media_token: Option<String>,
    pub instance_id: Option<String>,
    pub version: Option<String>,
    pub pid: Option<u32>,
    pub error_code: Option<String>,
    pub error_message: Option<String>,
    pub error_detail: Option<String>,
    pub log_path: Option<String>,
    pub attempt: u32,
}

struct Inner {
    snap: EngineSnapshot,
    child: Option<Child>,
    generation: u64,
    stderr_tail: VecDeque<String>,
}

#[derive(Clone)]
pub struct EngineManager {
    inner: Arc<Mutex<Inner>>,
}

/// How to start Python and where the engine package lives.
#[derive(Debug, Clone, PartialEq)]
pub struct Launch {
    pub program: PathBuf,
    pub prefix_args: Vec<String>,
    pub engine_root: PathBuf,
    pub data_dir: Option<PathBuf>,
    /// Installed Wumin: pictures go to Pictures\Wumin unless the user picked another folder in Settings.
    pub outputs_dir: Option<PathBuf>,
    /// Installed Wumin runs its own bundled Python: isolated from the computer's Python settings.
    pub bundled: bool,
}

impl EngineManager {
    pub fn new() -> Self {
        Self {
            inner: Arc::new(Mutex::new(Inner {
                snap: EngineSnapshot { status: "stopped".into(), ..Default::default() },
                child: None,
                generation: 0,
                stderr_tail: VecDeque::new(),
            })),
        }
    }

    pub fn snapshot(&self) -> EngineSnapshot {
        self.inner.lock().unwrap().snap.clone()
    }

    fn publish(&self, app: &AppHandle, generation: u64, f: impl FnOnce(&mut EngineSnapshot)) {
        let snap = {
            let mut g = self.inner.lock().unwrap();
            if g.generation != generation {
                return; // an older start attempt: ignore
            }
            f(&mut g.snap);
            g.snap.clone()
        };
        let _ = app.emit(STATE_EVENT, snap);
    }

    fn fail(&self, app: &AppHandle, generation: u64, code: &str, message: &str, detail: Option<String>) {
        self.publish(app, generation, |s| {
            s.status = "failed".into();
            s.error_code = Some(code.into());
            s.error_message = Some(message.into());
            s.error_detail = detail;
            s.url = None;
            s.port = None;
        });
    }

    /// Start (or restart) the engine without blocking the caller.
    pub fn start(&self, app: AppHandle) {
        self.stop_blocking();
        let token = random_token();
        let generation = {
            let mut g = self.inner.lock().unwrap();
            g.generation += 1;
            let attempt = g.snap.attempt + 1;
            g.snap = EngineSnapshot { status: "starting".into(), token: Some(token.clone()), attempt, ..Default::default() };
            g.stderr_tail.clear();
            g.generation
        };
        let _ = app.emit(STATE_EVENT, self.snapshot());
        let me = self.clone();
        thread::spawn(move || me.run(app, generation, token));
    }

    fn run(&self, app: AppHandle, generation: u64, token: String) {
        let launch = match resolve_launch(&app) {
            Ok(l) => l,
            Err((code, msg)) => return self.fail(&app, generation, &code, &msg, None),
        };
        let log_dir = launch.data_dir.clone().unwrap_or_else(|| launch.engine_root.join("data")).join("logs");
        let _ = std::fs::create_dir_all(&log_dir);
        let log_path = log_dir.join("engine_sidecar.log");
        let log = open_log(&log_path);
        self.publish(&app, generation, |s| s.log_path = Some(log_path.display().to_string()));

        let mut cmd = Command::new(&launch.program);
        if launch.bundled {
            // -I: ignore PYTHON* variables and user site-packages of whatever Python the computer has.
            // The bundled runtime finds the engine through its ._pth file, not the working folder.
            cmd.args(["-I", "-X", "utf8"]);
            for v in ["PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "PYTHONSAFEPATH", "PYTHONUSERBASE", "VIRTUAL_ENV"] {
                cmd.env_remove(v);
            }
        }
        cmd.args(&launch.prefix_args)
            .args(["-u", "-m", "engine", "serve", "--ready-json", "--parent-pid", &std::process::id().to_string()])
            .current_dir(&launch.engine_root)
            .env("LIS_API_TOKEN", &token)
            .env("PYTHONUNBUFFERED", "1")
            .env("PYTHONIOENCODING", "utf-8")
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        if let Some(d) = &launch.data_dir {
            let _ = std::fs::create_dir_all(d);
            cmd.env("LIS_DATA_DIR", d);
        }
        if let Some(o) = &launch.outputs_dir {
            if std::env::var_os("LIS_OUTPUTS_DIR").is_none() {
                cmd.env("LIS_OUTPUTS_DIR", o);
            }
        }
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            cmd.creation_flags(CREATE_NO_WINDOW);
        }
        let mut child = match cmd.spawn() {
            Ok(c) => c,
            Err(e) => {
                return self.fail(&app, generation, "python_not_found", "Wumin couldn't start its engine.",
                                 Some(format!("{}: {}", launch.program.display(), e)))
            }
        };
        let stdout = child.stdout.take();
        let stderr = child.stderr.take();
        let pid = child.id();
        {
            let mut g = self.inner.lock().unwrap();
            if g.generation != generation {
                let _ = child.kill();
                return;
            }
            g.child = Some(child);
            g.snap.pid = Some(pid);
        }

        if let Some(err) = stderr {
            let me = self.clone();
            let log = log.clone();
            thread::spawn(move || {
                for line in BufReader::new(err).lines().map_while(Result::ok) {
                    write_log(&log, &format!("[stderr] {line}"));
                    let mut g = me.inner.lock().unwrap();
                    g.stderr_tail.push_back(line);
                    if g.stderr_tail.len() > 40 {
                        g.stderr_tail.pop_front();
                    }
                }
            });
        }
        if let Some(out) = stdout {
            let me = self.clone();
            let app2 = app.clone();
            let log = log.clone();
            thread::spawn(move || {
                for line in BufReader::new(out).lines().map_while(Result::ok) {
                    write_log(&log, &format!("[stdout] {line}"));
                    if let Some(ev) = parse_line(&line) {
                        me.on_engine_line(&app2, generation, ev);
                    }
                }
            });
        }

        // Watch for the ready line (timeout) and for the process ending on its own.
        let started = Instant::now();
        loop {
            thread::sleep(Duration::from_millis(250));
            let (gen_now, status, exited) = {
                let mut g = self.inner.lock().unwrap();
                let exited = match g.child.as_mut() {
                    Some(c) => c.try_wait().ok().flatten().map(|s| s.code()),
                    None => Some(None),
                };
                (g.generation, g.snap.status.clone(), exited)
            };
            if gen_now != generation || status == "stopped" {
                return;
            }
            if let Some(code) = exited {
                // Give the stderr reader a moment to collect the last lines.
                thread::sleep(Duration::from_millis(300));
                let tail = self.stderr_tail();
                let already_failed = self.snapshot().status == "failed";
                {
                    let mut g = self.inner.lock().unwrap();
                    if g.generation == generation {
                        g.child = None;
                    }
                }
                if !already_failed {
                    self.fail(&app, generation, "engine_exited", "Wumin's engine stopped unexpectedly.",
                              Some(format!("exit code {:?}\n{tail}", code)));
                }
                return;
            }
            if status == "starting" && started.elapsed() > READY_TIMEOUT {
                let tail = self.stderr_tail();
                self.kill_child();
                return self.fail(&app, generation, "engine_start_timeout",
                                 "Wumin's engine is taking unusually long to start.", Some(tail));
            }
        }
    }

    fn on_engine_line(&self, app: &AppHandle, generation: u64, ev: EngineLine) {
        match ev {
            EngineLine::Ready { url, port, media_token, instance_id, version } => {
                self.publish(app, generation, |s| {
                    s.status = "ready".into();
                    s.url = Some(url);
                    s.port = Some(port);
                    s.media_token = Some(media_token);
                    s.instance_id = Some(instance_id);
                    s.version = Some(version);
                    s.error_code = None;
                    s.error_message = None;
                    s.error_detail = None;
                });
            }
            EngineLine::Error { code, message, detail } => self.fail(app, generation, &code, &message, detail),
            EngineLine::Other => {}
        }
    }

    fn stderr_tail(&self) -> String {
        let g = self.inner.lock().unwrap();
        g.stderr_tail.iter().cloned().collect::<Vec<_>>().join("\n")
    }

    fn kill_child(&self) {
        let mut g = self.inner.lock().unwrap();
        if let Some(mut c) = g.child.take() {
            let _ = c.kill();
            let _ = c.wait();
        }
    }

    /// Ask the engine to shut down over its API, wait, then kill if it is still there. Blocks up to ~6 s.
    pub fn stop_blocking(&self) {
        let (port, token, child) = {
            let mut g = self.inner.lock().unwrap();
            g.generation += 1; // detach any running watcher threads
            g.snap.status = "stopped".into();
            (g.snap.port, g.snap.token.clone(), g.child.take())
        };
        let Some(mut child) = child else { return };
        if let (Some(port), Some(token)) = (port, token) {
            let _ = post_shutdown(port, &token);
            let t = Instant::now();
            while t.elapsed() < SHUTDOWN_WAIT {
                if let Ok(Some(_)) = child.try_wait() {
                    return;
                }
                thread::sleep(Duration::from_millis(100));
            }
        }
        let _ = child.kill();
        let _ = child.wait();
    }
}

// ---- helpers (pure where possible, unit-tested below) -----------------------------------------------

#[derive(Debug, PartialEq)]
pub enum EngineLine {
    Ready { url: String, port: u16, media_token: String, instance_id: String, version: String },
    Error { code: String, message: String, detail: Option<String> },
    Other,
}

pub fn parse_line(line: &str) -> Option<EngineLine> {
    let t = line.trim();
    if !t.starts_with('{') {
        return None;
    }
    let v: serde_json::Value = serde_json::from_str(t).ok()?;
    let s = |k: &str| v.get(k).and_then(|x| x.as_str()).map(String::from);
    match v.get("event")?.as_str()? {
        "ready" => Some(EngineLine::Ready {
            url: s("url")?,
            port: u16::try_from(v.get("port")?.as_u64()?).ok()?,
            media_token: s("media_token")?,
            instance_id: s("instance_id").unwrap_or_default(),
            version: s("version").unwrap_or_default(),
        }),
        "error" => Some(EngineLine::Error {
            code: s("code").unwrap_or_else(|| "engine_error".into()),
            message: s("message").unwrap_or_else(|| "The engine reported a problem.".into()),
            detail: v.get("running").map(|r| r.to_string()),
        }),
        _ => Some(EngineLine::Other),
    }
}

pub fn random_token() -> String {
    let mut buf = [0u8; 32];
    getrandom::fill(&mut buf).expect("OS random generator unavailable");
    buf.iter().map(|b| format!("{b:02x}")).collect()
}

fn post_shutdown(port: u16, token: &str) -> std::io::Result<()> {
    let addr: SocketAddr = ([127, 0, 0, 1], port).into();
    let mut s = TcpStream::connect_timeout(&addr, Duration::from_secs(2))?;
    s.set_read_timeout(Some(Duration::from_secs(2)))?;
    write!(s, "POST /api/v1/shutdown HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nAuthorization: Bearer {token}\r\n\
               Content-Length: 0\r\nConnection: close\r\n\r\n")?;
    let mut buf = [0u8; 256];
    let _ = s.read(&mut buf);
    Ok(())
}

type Log = Arc<Mutex<Option<File>>>;

fn open_log(path: &Path) -> Log {
    // Keep the log small: start over when it passes 5 MB.
    let too_big = std::fs::metadata(path).map(|m| m.len() > 5 * 1024 * 1024).unwrap_or(false);
    let f = OpenOptions::new().create(true).append(!too_big).write(true).truncate(too_big).open(path).ok();
    let log = Arc::new(Mutex::new(f));
    write_log(&log, &format!("==== Wumin engine session, app pid {} ====", std::process::id()));
    log
}

fn write_log(log: &Log, line: &str) {
    if let Some(f) = log.lock().unwrap().as_mut() {
        let _ = writeln!(f, "{}", redact(line));
    }
}

/// The ready line carries the media token (it lets the window load images). It has no business in a log file.
fn redact(line: &str) -> String {
    // matches "media_token":"…" and "media_token": "…" (Python's json puts a space after the colon)
    let key = "\"media_token\":";
    let Some(i) = line.find(key) else { return line.to_string() };
    let after = i + key.len();
    let rest = &line[after..];
    let ws = rest.len() - rest.trim_start().len();
    let start = after + ws;
    if !line[start..].starts_with('"') {
        return line.to_string();
    }
    match line[start + 1..].find('"') {
        Some(end) => format!("{}\"***\"{}", &line[..start], &line[start + 1 + end + 1..]),
        None => line.to_string(),
    }
}

/// Where Python and the engine are. Order: explicit environment overrides, the runtime bundled with an installed
/// Wumin, then (debug builds only) the developer setup this binary was built from. A release build never looks at
/// the developer's folders or Python.
fn resolve_launch(app: &AppHandle) -> Result<Launch, (String, String)> {
    let bundled = app.path().resource_dir().ok().map(|r| r.join("runtime"));
    // Per-user data: %LOCALAPPDATA%\com.wumin.desktop (kept apart from the program folder, so an update or an
    // uninstall never touches it unless the user ticks "delete app data" in the uninstaller).
    let app_data = app.path().app_local_data_dir().ok();
    let pictures = app.path().picture_dir().ok().map(|p| p.join("Wumin"));
    let dev_root = if cfg!(debug_assertions) {
        Some(PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..").join(".."))
    } else {
        None
    };
    choose_launch(
        LaunchEnv {
            python: std::env::var_os("WUMIN_PYTHON").map(PathBuf::from),
            root: std::env::var_os("WUMIN_ENGINE_ROOT").map(PathBuf::from),
            data: std::env::var_os("WUMIN_DATA_DIR").map(PathBuf::from),
        },
        bundled,
        app_data,
        pictures,
        dev_root,
        std::env::var_os("LOCALAPPDATA").map(PathBuf::from),
        |p| p.exists(),
    )
}

#[derive(Default)]
pub struct LaunchEnv {
    pub python: Option<PathBuf>,
    pub root: Option<PathBuf>,
    pub data: Option<PathBuf>,
}

pub fn bundled_python(rt: &Path) -> PathBuf {
    if cfg!(windows) {
        rt.join("python").join("python.exe")
    } else {
        rt.join("python").join("bin").join("python3")
    }
}

pub fn choose_launch(
    env: LaunchEnv,
    bundled_runtime: Option<PathBuf>,
    app_data: Option<PathBuf>,
    pictures: Option<PathBuf>,
    dev_root: Option<PathBuf>,
    localappdata: Option<PathBuf>,
    exists: impl Fn(&Path) -> bool,
) -> Result<Launch, (String, String)> {
    let is_engine = |root: &Path| exists(&root.join("engine").join("__init__.py"));
    // 1. installed Wumin: <resources>/runtime/python/python.exe + <resources>/runtime/engine/...
    if env.python.is_none() && env.root.is_none() {
        if let Some(rt) = bundled_runtime.as_ref() {
            let py = bundled_python(rt);
            if exists(&py) && is_engine(rt) {
                return Ok(Launch { program: py, prefix_args: vec![], engine_root: rt.clone(),
                                   data_dir: env.data.or(app_data), outputs_dir: pictures, bundled: true });
            }
        }
    }
    // 2. development: the project folder (or WUMIN_ENGINE_ROOT) with a Python 3.11+ already on this PC
    let Some(root) = env.root.or(dev_root) else {
        return Err(("engine_missing".into(),
                    "Wumin's engine files are missing from its installation. Reinstall Wumin to repair it.".into()));
    };
    if !is_engine(&root) {
        return Err(("engine_missing".into(), format!("Wumin's engine files were not found in {}", root.display())));
    }
    let dev = |program: PathBuf, prefix_args: Vec<String>| Launch {
        program, prefix_args, engine_root: root.clone(), data_dir: env.data.clone(), outputs_dir: None, bundled: false,
    };
    if let Some(py) = env.python.clone() {
        return Ok(dev(py, vec![]));
    }
    if let Some(l) = localappdata {
        for v in ["Python313", "Python312", "Python311"] {
            let py = l.join("Programs").join("Python").join(v).join("python.exe");
            if exists(&py) {
                return Ok(dev(py, vec![]));
            }
        }
    }
    Ok(dev(PathBuf::from("py"), vec!["-3".into()]))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashSet;

    #[test]
    fn media_token_is_not_logged() {
        let l = r#"{"event":"ready","port":5000,"media_token":"secret123","version":"0.3.0"}"#;
        let r = redact(l);
        assert!(!r.contains("secret123"));
        assert!(r.contains(r#""media_token":"***""#));
        assert_eq!(redact("plain line"), "plain line");
        let spaced = r#"{"event": "ready", "media_token": "abcSECRET", "version": "0.4.0"}"#;
        assert_eq!(redact(spaced), r#"{"event": "ready", "media_token": "***", "version": "0.4.0"}"#);
    }

    #[test]
    fn parses_ready_and_error_lines() {
        let r = parse_line(r#"{"event":"ready","url":"http://127.0.0.1:5000","port":5000,"pid":1,"version":"0.3.0","instance_id":"abc","media_token":"mt"}"#);
        assert_eq!(r, Some(EngineLine::Ready { url: "http://127.0.0.1:5000".into(), port: 5000, media_token: "mt".into(),
                                               instance_id: "abc".into(), version: "0.3.0".into() }));
        match parse_line(r#"{"event":"error","code":"engine_already_running","message":"x","running":{"pid":7}}"#) {
            Some(EngineLine::Error { code, detail, .. }) => {
                assert_eq!(code, "engine_already_running");
                assert!(detail.unwrap().contains("7"));
            }
            other => panic!("{other:?}"),
        }
        assert_eq!(parse_line("Engine API listening on ..."), None);
        assert_eq!(parse_line("{not json"), None);
        assert_eq!(parse_line(r#"{"event":"ready","url":"x"}"#), None); // incomplete ready is not trusted
        assert_eq!(parse_line(r#"{"event":"stopped"}"#), Some(EngineLine::Other));
    }

    #[test]
    fn tokens_are_long_and_unique() {
        let a = random_token();
        assert_eq!(a.len(), 64);
        assert_ne!(a, random_token());
    }

    fn fs(paths: &[&str]) -> impl Fn(&Path) -> bool {
        let set: HashSet<PathBuf> = paths.iter().map(PathBuf::from).collect();
        move |p: &Path| set.contains(p)
    }

    fn win_py(rt: &str) -> String {
        bundled_python(Path::new(rt)).to_string_lossy().replace('\\', "/")
    }

    #[test]
    fn prefers_bundled_runtime_when_installed() {
        let py = win_py("R/runtime");
        let exists = fs(&[py.as_str(), "R/runtime/engine/__init__.py", "D/engine/__init__.py"]);
        let l = choose_launch(LaunchEnv::default(), Some("R/runtime".into()), Some("A".into()), Some("P/Wumin".into()),
                              Some("D".into()), Some("L".into()), exists).unwrap();
        assert_eq!(l.program, bundled_python(Path::new("R/runtime")));
        assert!(l.bundled);
        assert_eq!(l.data_dir, Some(PathBuf::from("A")));          // never the program folder
        assert_eq!(l.outputs_dir, Some(PathBuf::from("P/Wumin")));
    }

    #[test]
    fn release_build_without_runtime_never_uses_dev_folders() {
        let exists = fs(&["D/engine/__init__.py", "L/Programs/Python/Python312/python.exe"]);
        let e = choose_launch(LaunchEnv::default(), Some("R/runtime".into()), Some("A".into()), None, None,
                              Some("L".into()), exists).unwrap_err();
        assert_eq!(e.0, "engine_missing");
    }

    #[test]
    fn dev_uses_project_and_installed_python() {
        let exists = fs(&["D/engine/__init__.py", "L/Programs/Python/Python312/python.exe"]);
        let l = choose_launch(LaunchEnv::default(), Some("R/runtime".into()), Some("A".into()), None, Some("D".into()),
                              Some("L".into()), exists).unwrap();
        assert_eq!(l.engine_root, PathBuf::from("D"));
        assert_eq!(l.program, PathBuf::from("L/Programs/Python/Python312/python.exe"));
        assert_eq!(l.data_dir, None);
        assert!(!l.bundled);
    }

    #[test]
    fn env_overrides_and_missing_engine() {
        let exists = fs(&["E/engine/__init__.py"]);
        let env = LaunchEnv { python: Some("P".into()), root: Some("E".into()), data: Some("X".into()) };
        let l = choose_launch(env, None, None, None, Some("D".into()), None, &exists).unwrap();
        assert_eq!((l.program, l.engine_root, l.data_dir), (PathBuf::from("P"), PathBuf::from("E"), Some(PathBuf::from("X"))));
        let e = choose_launch(LaunchEnv::default(), None, None, None, Some("D".into()), None, &exists).unwrap_err();
        assert_eq!(e.0, "engine_missing");
    }
}
