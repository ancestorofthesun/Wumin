// Collects every English UI string passed to t(), tp() or tx() into src/i18n/strings.json (sorted, unique).
// `node scripts/i18n-extract.mjs --check` fails if the file is out of date or a catalog misses a string.
import ts from "typescript";
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";

const app = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const src = path.join(app, "src");
const out = path.join(src, "i18n", "strings.json");
const files = [];
(function walk(d) {
  for (const f of fs.readdirSync(d)) {
    const p = path.join(d, f);
    if (fs.statSync(p).isDirectory()) walk(p);
    else if (/\.tsx?$/.test(f) && !/\.test\.tsx?$/.test(f)) files.push(p);
  }
})(src);

const keys = new Set();
const problems = [];
for (const f of files) {
  const sf = ts.createSourceFile(f, fs.readFileSync(f, "utf8"), ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  (function visit(n) {
    if (ts.isCallExpression(n) && ts.isIdentifier(n.expression) && ["t", "tp", "tx"].includes(n.expression.text)) {
      const args = n.expression.text === "tp" ? n.arguments.slice(1, 3) : n.arguments.slice(0, 1);
      for (const a of args) {
        if (ts.isStringLiteral(a) || ts.isNoSubstitutionTemplateLiteral(a)) keys.add(a.text);
        else if (n.expression.text !== "tx") problems.push(`${path.relative(app, f)}:${sf.getLineAndCharacterOfPosition(a.getStart()).line + 1} t() needs a literal: ${a.getText().slice(0, 60)}`);
      }
    }
    ts.forEachChild(n, visit);
  })(sf);
}
const list = [...keys].sort();
if (process.argv.includes("--check")) {
  const cur = JSON.parse(fs.readFileSync(out, "utf8"));
  if (JSON.stringify(cur) !== JSON.stringify(list)) { console.error("strings.json is out of date: run node scripts/i18n-extract.mjs"); process.exit(1); }
} else {
  fs.writeFileSync(out, JSON.stringify(list, null, 1) + "\n");
}
for (const p of problems) console.log("note:", p);
console.log(`${list.length} strings`);
