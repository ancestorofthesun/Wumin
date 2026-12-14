<h1 align="center">Wumin</h1>

<p align="center">
  <b>평범한 말로 설명하기만 하면 내 Windows PC에서 애니메이션 스타일 그림을 만들 수 있습니다.</b><br>
  Wumin은 필요한 무료 도구를 설치하고, 백그라운드에서 대신 실행하며, 모든 것을 내 컴퓨터 안에 둡니다.
</p>

<p align="center">
  <img alt="Windows 10 / 11" src="https://img.shields.io/badge/Windows-10%20%C2%B7%2011-c0392b?style=flat-square">
  <img alt="NVIDIA 그래픽 카드" src="https://img.shields.io/badge/GPU-NVIDIA-555?style=flat-square">
  <img alt="로컬에서 실행" src="https://img.shields.io/badge/runs-on%20your%20PC-c0392b?style=flat-square">
  <img alt="라이선스" src="https://img.shields.io/badge/license-MIT-555?style=flat-square">
</p>

<p align="center">
  <a href="../../README.md">English</a> ·
  <a href="README.es.md">Español</a> ·
  <a href="README.fr.md">Français</a> ·
  <a href="README.sv.md">Svenska</a> ·
  <a href="README.zh-CN.md">简体中文</a> ·
  <a href="README.ja.md">日本語</a> ·
  <b>한국어</b>
</p>

<!-- SCREENSHOT: docs/screenshots/create.png — 완성된 그림, 설명, 선택한 스타일이 보이는 ‘만들기’ 화면 -->

---

## Wumin이란

Wumin은 로컬에서 AI 이미지를 생성하는 데스크톱 앱입니다. 보고 싶은 장면을 쓰고(“해 질 녘 매화나무 아래에서 쉬는 여검객”)
스타일을 고르면, Wumin이 내 그래픽 카드로 그림을 그립니다. 어떤 것도 온라인 이미지 서비스로 보내지 않습니다.

Wumin은 내부에서 두 가지 무료 프로그램을 다룹니다.

- **[Forge Neo](https://github.com/Haoming02/sd-webui-forge-classic/tree/neo)** 가 그림을 그립니다. Wumin이 대신 설치하고,
  필요할 때 시작하며, 끝나면 멈춥니다.
- **[LM Studio](https://lmstudio.ai)** (선택)는 작은 언어 모델을 실행해 내 설명을 이미지 모델이 이해하는 프롬프트로
  바꿉니다. 없으면 Wumin이 내 말과 스타일 고유의 태그로 프롬프트를 만듭니다.

Wumin은 Windows 전용입니다.

## 기능

- **태그 대신 설명으로.** 평범한 문장을 쓰면 프롬프트 도우미가 주제, 배경, 구도, 분위기를 파악해 프롬프트를 만듭니다.
  각 그림의 세부 정보에서 Wumin이 실제로 보낸 프롬프트를 볼 수 있습니다.
- 두 모델 계열을 위한 **엄선된 스타일 11개**: **Anima**에는 Anime Through the Lens, Flat Color, Madruga3D, MeMaAni,
  Painterly, Wumin's Enhanced, **Illustrious XL**에는 Marvel Rivals, Xu Er Thick Paint, Disney Golden Age,
  Breath of the Wild, Pixel Art. 각 모델의 기본 스타일도 있습니다. 어떤 스타일이든 내 스타일로 저장할 수 있습니다.
- 보통은 태그나 LoRA가 필요한 것을 **간단한 조절**로: 빛(Anima), 나이와 피부색(Illustrious).
- 저장해 두고 다시 쓰는 **캐릭터**. 캐릭터마다 자기 문장으로 설명됩니다.
- 그림마다 모든 설정을 남기는 **갤러리**. 이미지 투 이미지, 인페인팅(일부를 칠해서 바꾸기), 업스케일을 지원합니다.
- **라이브러리와 탐색:** 내 모델과 LoRA를 확인하고, Civitai와 Hugging Face를 검색하고, 체크섬을 확인한 뒤 올바른 Forge
  폴더에 설치합니다. 커뮤니티 게시물에서 다른 사람이 그림을 어떻게 만들었는지 볼 수 있습니다.
- **얼굴 및 손** 보정(ADetailer)은 설정 중에 Forge Neo와 함께 설치됩니다.
- **기본은 안전.** 안전 모드가 처음부터 켜져 있으며, 어린이나 청소년 그림은 설정과 관계없이 항상 안전으로 만듭니다.
- **7개 언어:** English, Español, Français, Svenska, 简体中文, 日本語, 한국어. 어두운 테마와 밝은 테마도 있습니다.
- 초기 설정 후 앱 **둘러보기**가 이어집니다.

<!-- SCREENSHOT: docs/screenshots/gallery.png — 그림 하나를 연 갤러리와 설정 패널 -->
<!-- SCREENSHOT: docs/screenshots/library.png — 스타일 검색에 대한 Civitai 결과가 보이는 ‘탐색’ -->

## 시스템 요구 사항

| | |
|---|---|
| 운영 체제 | Windows 10 또는 11, 64비트 |
| 그래픽 카드 | NVIDIA(Forge Neo에 필요). Wumin은 8 GB RTX 4060에서 개발하고 측정했으며, 메모리가 더 적은 카드는 시험하지 않았습니다 |
| 메모리 | 32 GB RAM에서 시험했습니다. RAM 15 GB 이상, 비디오 메모리 7.5 GB 이상이면 더 큰 도우미 모델을 추천합니다 |
| 디스크 공간 | Forge Neo에 약 20 GB, 그리고 Anima 5.6 GB, WAI-Illustrious 6.9 GB, 도우미 모델 2.7–5.6 GB |
| 인터넷 | 초기 설정 중과 모델이나 스타일을 설치할 때 필요합니다. 그림 만들기는 오프라인에서도 됩니다 |
| 계정 | 스타터 모델과 대부분의 스타일에는 무료 Civitai 계정과 API 키가 필요합니다(아래 참고) |

## 설치

1. 이 저장소의 Releases 페이지에서 **`WuminSetup.exe`** 를 내려받습니다.
2. 실행합니다. 현재 Windows 사용자에게만 설치되므로 관리자 권한이 필요 없습니다. 첫 화면에서 설치 프로그램 언어를 고릅니다.
3. 설치 프로그램에 아직 코드 서명이 없어 **“Windows의 PC 보호”** 가 나타날 수 있습니다. **추가 정보 → 실행**을 고르세요.
4. 시작 메뉴나 바탕 화면 바로 가기에서 Wumin을 실행합니다. 처음 실행하면 초기 설정이 열립니다.

### 설치 프로그램에 들어 있는 것과 들어 있지 않은 것

설치 프로그램에는 Wumin 자체만 들어 있어 작습니다(약 14 MB).

| 설치 프로그램에 포함 | 초기 설정 중 공식 출처에서 내려받음 |
|---|---|
| Wumin 앱(`wumin.exe`) | Forge Neo(GitHub에서) |
| Wumin 엔진만 쓰는 자체 Python 3.13(임베디드) | Forge Neo 설치에 쓰는 휴대용 Git과 uv |
| Wumin 엔진 | PyTorch와 Forge의 기타 패키지(Forge 자체 설치 과정이 설치) |
| 엄선된 스타일 11개와 LoRA 프로필 15개(설정만, 모델 파일 없음) | 스타터 모델: Anima(텍스트 인코더와 VAE 포함)와 WAI-Illustrious v17 |
| | 도우미 모델(Qwen3.5 9B 또는 4B), LM Studio 모델 폴더로 |
| | 각 스타일의 LoRA, 그 스타일을 설치할 때 |

LM Studio는 Wumin이 내려받지 않습니다. 자체 설치 프로그램과 이용 약관이 있어 초기 설정에서 단계별로 안내합니다.
PC에 미리 Python, Git, uv가 있을 필요가 없으며, 이미 있는 것을 Wumin이 바꾸지도 않습니다.

## 처음 설정

초기 설정은 단계 목록으로, 순서대로 진행하거나 건너뛰고 나중에 다시 할 수 있습니다(설정 → 초기 설정 및 둘러보기).

1. **언어.** 첫 화면에서 고르거나 Windows를 따릅니다.
2. **Forge Neo.** Wumin이 기존 Forge Neo를 찾거나 `C:\Wumin\Forge-Neo` 에 자체 사본을 설치합니다(다른 빈 폴더를 골라도
   됩니다). 6–10 GB, 15–40분 정도 걸립니다. 중단되면 **계속**으로 멈춘 곳부터 이어갑니다.
3. **LM Studio** (선택). Wumin이 LM Studio 다운로드 페이지를 열고, 설치 프로그램의 클릭 하나하나를 스크린숏으로 보여 줍니다.
4. **Civitai 키.** API 키를 붙여 넣습니다(다음 절 참고).
5. **스타터 모델.** Anima, Illustrious 또는 둘 다 내려받습니다. Wumin이 Forge 폴더에 넣고 검증합니다.
6. **도우미 모델.** Wumin이 하드웨어에 맞춰 Qwen3.5 9B 또는 4B를 추천하고 LM Studio로 내려받습니다.
7. **연결.** Wumin이 LM Studio 로컬 서버를 시작하고 도우미가 응답하는지 확인합니다.

이어서 짧은 앱 둘러보기가 나옵니다.

<!-- SCREENSHOT: docs/screenshots/setup.png — Forge Neo 단계 중의 초기 설정 화면 -->

## Civitai API 키

스타터 모델과 스타일 LoRA는 Civitai에 있으며, 많은 제작자가 로그인한 사용자에게만 다운로드를 허용합니다. Wumin은 브라우저와
마찬가지로 내 키를 사용해 내려받습니다.

1. [civitai.com](https://civitai.com) 에 로그인합니다(계정은 무료).
2. **Account settings** 를 열고 **Security & Apps** 로 이동한 뒤, **API Keys** 에서 **Add API key** 를 고릅니다.
3. 이름을 정해 만들고 복사합니다.
4. Wumin 초기 설정에, 또는 나중에 **설정 → 계정**에 붙여 넣습니다.

키는 Windows 자격 증명 관리자에 저장되고, 설정 파일이나 로그에는 절대 기록되지 않으며, Wumin은 마지막 네 글자만 보여 줍니다.
설정에서 언제든 삭제할 수 있습니다. Wumin에서 Civitai를 둘러보는 것은 키 없이도 됩니다.

## LM Studio와 프롬프트 도우미

프롬프트 도우미는 선택 사항이지만 추천합니다. 내가 쓴 문장을 읽고, 이미지 모델이 학습한 영어 태그 형식 프롬프트로
바꿉니다.

- **모델:** 그래픽 카드가 7.5 GB 이상이고 PC RAM이 15 GB 이상이면 **Qwen3.5 9B**(Q4_K_M, 5.6 GB), 그렇지 않으면
  **Qwen3.5 4B**(Q4_K_M, 2.7 GB)를 추천합니다. RTX 4060에서 설명 하나당 9B는 약 5.4초, 4B는 약 2.8초 걸렸습니다
  ([측정 결과](../LLM_HARDWARE_PROFILES.md)).
- **메모리:** 그림을 그리는 동안 Wumin이 언어 모델을 내리므로, 그래픽 카드 한 장으로 둘 다 쓸 수 있습니다.
- **서버:** 도우미가 필요하면 Wumin이 LM Studio 로컬 서버를 시작합니다. 직접 시작한 서버는 Wumin이 그대로 둡니다.

## 개인정보와 내 파일

Wumin에는 계정도, 원격 분석도, 사용 통계도 없습니다. 인터넷에는 내가 고른 것(Forge Neo, 모델, LoRA, 미리 보기)을
내려받을 때와 라이브러리나 탐색에서 Civitai·Hugging Face를 검색할 때만 연결합니다. 설명과 그림은 내 PC에 남습니다.

| 무엇 | 어디 |
|---|---|
| 앱 | `%LOCALAPPDATA%\Wumin` |
| 설정, 기록, 프로필, 다운로드, 로그, 캐시 | `%LOCALAPPDATA%\com.wumin.desktop` |
| 내 그림 | `사진\Wumin`(`Pictures\Wumin`) |
| Forge Neo와 그 모델·LoRA(Wumin이 설치한 경우) | `C:\Wumin\Forge-Neo` 또는 고른 폴더 |
| 도우미 모델 | LM Studio 모델 폴더 |
| API 키 | Windows 자격 증명 관리자 |

Wumin과 엔진은 `127.0.0.1` 로만 통신하며, 세션마다 무작위 포트와 새 토큰을 씁니다.

## 업데이트와 제거

- **업데이트:** 새 `WuminSetup.exe` 를 실행합니다. 설정, 기록, 그림은 그대로 남습니다.
- **제거:** Windows 설정 → 앱 → **Wumin**. ‘delete app data’를 체크하지 않으면 데이터는 남습니다. `사진\Wumin` 의 그림,
  Forge Neo와 그 모델, LM Studio는 별개이므로 직접 지울 때까지 남습니다.

## 문제 해결

| 문제 | 해 볼 것 |
|---|---|
| “Windows의 PC 보호” | 설치 프로그램에 아직 코드 서명이 없습니다. **추가 정보 → 실행**을 고르세요. |
| Forge Neo 설치가 멈춤 | 인터넷 연결과 남은 디스크 공간을 확인한 뒤 **계속**을 고르세요. 멈춘 곳부터 이어집니다. |
| 다운로드가 ‘로그인 필요’(401/403)로 실패 | **설정 → 계정**에서 Civitai API 키를 추가하거나 확인하세요. |
| 첫 그림이 오래 걸리고 퍼센트가 안 보임 | Forge가 모델을 불러오는 중이며 그동안 진행률을 알려 주지 않습니다(기준 PC에서 약 45초). |
| 프롬프트 도우미가 응답하지 않음 | LM Studio가 설치되어 있고 모델을 내려받았는지 확인한 뒤, **설정 → 초기 설정 및 둘러보기**에서 ‘연결’ 단계를 다시 하세요. |
| ‘얼굴 및 손’이 회색으로 비활성 | Forge의 ADetailer 확장이나 감지 모델이 없습니다. 옵션 아래(또는 설정)에서 **얼굴 및 손 추가**를 누르면 Wumin이 설치합니다. |
| 직접 시작한 Forge에서 파일 이름에 중국어·일본어·이모지가 있는 LoRA가 실패 | Forge 시작을 Wumin에 맡기거나, 직접 시작하기 전에 `PYTHONIOENCODING=utf-8` 를 설정하세요. |
| 그 밖의 문제 | [알려진 문제](../KNOWN_ISSUES.md)(영어)를 보세요. 로그는 `%LOCALAPPDATA%\com.wumin.desktop\logs` 에 있습니다. |

## 버그 신고와 기여

버그 신고와 pull request를 환영합니다. 먼저 [CONTRIBUTING.md](../../CONTRIBUTING.md)(영어)를 읽어 주세요. 신고에 넣을
내용(Wumin 버전, Windows 버전, 그래픽 카드, 재현 단계, 키를 지운 관련 로그 줄), 테스트 실행 방법, 번역 방식이 나와 있습니다.
GitHub의 issue 템플릿을 사용해 주세요.

## 소스에서 빌드하기

Windows에서 `WuminSetup.exe` 를 빌드하는 방법은 [docs/BUILDING.md](../BUILDING.md), 엔진과 로컬 API, 데스크톱 앱은
[docs/DEVELOPMENT.md](../DEVELOPMENT.md)(영어)를 보세요.

## Wumin이 무료 오픈 소스인 이유

저는 이 앱을 만드는 데 Claude를 도구로 썼습니다. 저는 AI 찬성도 반대도 아닌, 소비자 편입니다. 기업은 아무것도 소유하지 않고
사용자가 모든 것을 소유해야 한다고 생각합니다. 창의력을 빌려 써야 하거나, 창작에 필요한 도구 앞에서 가로막혀서는 안 됩니다.
힘은 창작자의 손에 있어야 하기에 이 프로젝트는 오픈 소스입니다.

<sub><i>고지: 이 프로젝트는 코딩 도구인 Claude(Anthropic)의 도움을 받아 만들어졌습니다.</i></sub>

### 포크에 대해

Wumin은 무료 오픈 소스이며, 그 위에 계속 쌓아 가라고 만든 것입니다. 포크하고, 바꾸고, 내 것으로 만드세요. 그렇게 할 때는
코드 안의 원래 저작권 표시(`© 2026 Aden`)를 남기고, 여전히 Wumin인 부분에는 Wumin이라는 이름을 유지하고, 출처 표시도 그대로
두세요. 저는 커뮤니티를 위해 만들었지, 누군가 자기 이름을 붙여 다시 팔게 하려고 만든 것이 아닙니다.

## 감사의 말

Wumin은 다른 사람들의 작업 위에 서 있습니다. Haoming02의 Forge Neo(lllyasviel의 Forge와 AUTOMATIC1111의 Stable Diffusion
WebUI 기반), LM Studio, CircleStone Labs의 Anima 모델, WAI0731의 WAI-Illustrious(OnomaAI의 Illustrious XL 기반), Alibaba
Qwen 팀의 Qwen, Tauri, React, Python, 그리고 여기에 스타일이 실린 모든 LoRA 제작자에게 감사드립니다.

설치 프로그램에 포함된 구성 요소의 라이선스는 [docs/THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md)(영어)를 보세요.

## 라이선스

MIT. [LICENSE](../../LICENSE)를 보세요.

© 2026 Aden. All rights reserved.
