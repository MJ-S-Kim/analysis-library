# analysis-library 작업 지침

데이터 품질 점검, 탐색 분석, 예측 모델 개발과 평가에 쓰는 범용 파이썬 패키지. 특정 회사나 프로젝트에만 맞는 코드는 넣지 않는다. 이 파일만 읽고도 환경 준비부터 개발까지 진행할 수 있게 쓴다. 한국어로 답한다.

## 가장 중요한 규칙: 이 저장소는 공개다
- 다음은 이 저장소에 **커밋하지 않는다**: 실데이터(샘플·집계·그래프·노트북 출력 포함), 회사·고객·사내 시스템 이름, 실제 컬럼명과 업무 규칙, 사내 주소·계정.
- 회사 전용 코드(데이터 로더, 컬럼 매핑, 실제 설정, 분석 노트북)는 클론 폴더 **밖**의 별도 폴더(예: `../analysis-work/`)에 두고, 거기서 `analysis_library`를 import한다. 의존 방향은 회사 전용 → analysis-library 한쪽뿐이다.
- 회사 PC에서는 **받기(clone·pull)만 하고 push하지 않는다.** 클론 직후 push를 막아 둔다: `git remote set-url --push origin DISABLED`

## 먼저 구분할 것: 어디에서 작업하는가
`git remote get-url --push origin`의 결과로 구분한다. 판단이 서지 않으면 사용자에게 묻는다.

| | 회사 PC (`DISABLED`, 또는 방금 클론함) | 개발 PC (저장소 주소가 나옴) |
|---|---|---|
| 이 저장소의 파일 | **고치지 않는다.** 읽고 실행만 한다 | 아래 개발 기준에 따라 고친다 |
| 새로 쓰는 코드 | 모두 `../analysis-work/`에 둔다 | `src/`, `tests/`, `docs/` |
| 라이브러리에 문제가 있으면 | 고치지 말고 증상을 정리해 사용자에게 알린다 | 고치고 테스트를 추가한다 |
| 주로 할 일 | 환경 준비 → `templates/site/LOADER_GUIDE.md` | 기능 개발 |

회사 PC에서 이 저장소의 파일을 고치면 다음 `git pull`이 충돌로 멈추고, 고친 내용은 밖으로 전달되지 않는다.

## 사용자에게 먼저 물을 것
아래는 코드나 데이터만 보고 정할 수 없다. 답을 받기 전에는 진행하지 않는다. 선택지와 각각의 영향을 함께 적어 묻는다.

- 컬럼의 뜻, 한 행의 의미, 고유 키, 예측할 값과 기준 날짜
- 결측·중복·음수·극단값을 지우거나 바꾸는 일
- 기록이 없는 기간을 수요 0으로 볼지 여부(`fill_value`)
- 집계 단위, 예측 지평, 평가 지표, 학습에 쓸 기간
- 프로그램이나 새 패키지의 설치, 파일 삭제와 덮어쓰기
- 오류를 두 번 고쳐도 해결되지 않을 때의 다음 방법

반대로 읽기, 실행, 건수 세기는 묻지 않고 한다. 끝나면 실행한 명령과 출력의 숫자를 그대로 보고하고, 실행하지 않았거나 실패한 것은 그렇게 적는다.

## 처음 클론했을 때: 환경 준비
순서대로 진행하고, 끝나면 파이썬 버전·패키지 버전·테스트 결과·실패 항목을 요약해 알린다.

1. 위의 push 차단 명령을 실행한다.
2. `py -0p`로 파이썬 3.11 이상(권장 3.12, 64비트)을 찾는다. `py`가 없으면 `where.exe python`과 아래의 사용자 설치 경로를 확인한다. `WindowsApps` 경로에 있고 실행해도 버전이 나오지 않는 것은 Store로 연결만 하는 별칭이므로 제외한다.
3. 없으면 설치 방법과 약관 동의 옵션을 알리고 **사용자 확인을 받은 뒤** 사용자 계정에만 설치한다. 비대화형 셸에서는 소스와 패키지의 약관 질문을 각각 처리하고 설치 창도 끈다.
   ```
   winget install --id Python.Python.3.12 --exact --source winget --scope user --custom "InstallLauncherAllUsers=0" --silent --disable-interactivity --accept-source-agreements --accept-package-agreements
   ```
   `winget`을 쓸 수 없으면 python.org의 3.12.10 64비트 설치 파일을 받은 폴더에서 실행한다.
   - PowerShell은 설치가 끝날 때까지 기다린다. `Start-Process -Wait -FilePath ./python-3.12.10-amd64.exe -ArgumentList '/quiet InstallAllUsers=0 InstallLauncherAllUsers=0'`
   - Git Bash는 `/quiet`의 경로 변환을 막는다. `MSYS2_ARG_CONV_EXCL=/quiet ./python-3.12.10-amd64.exe /quiet InstallAllUsers=0 InstallLauncherAllUsers=0`
4. 저장소 폴더에서 가상환경을 만든다. 3.12가 아닌 버전은 선택한 버전과 경로로 바꾼다. 설치 직후 현재 셸에서 `py`를 찾지 못하거나 런처가 없으면 첫 줄만 아래의 셸별 명령으로 대체한다.
   - PowerShell은 `& "$env:LOCALAPPDATA/Programs/Python/Python312/python.exe" -m venv .venv`
   - Git Bash는 `"$(cygpath -u "$LOCALAPPDATA")/Programs/Python/Python312/python.exe" -m venv .venv`

   ```
   py -3.12 -m venv .venv
   ./.venv/Scripts/python.exe -m pip install -e ".[dev]"
   ./.venv/Scripts/python.exe -m pytest
   ./.venv/Scripts/python.exe -X utf8 examples/backtest_synthetic.py
   ```
   - **정상**: pytest의 마지막 줄에 `passed`가 나오고 `failed`와 `error`가 없다. `skipped`는 선택 패키지(pyarrow 등)가 없어 건너뛴 것이므로 괜찮다. 예제는 `synthetic`이 표시된 표를 출력한다.
   - **수집 단계에서 `error`가 여러 개 나오면** `-e` 없이 설치했을 가능성이 크다. 위의 설치 명령을 그대로 다시 실행한다.
   - **`failed`가 나오면** 코드나 테스트를 고치지 않는다. 테스트 이름과 `E`로 시작하는 줄을 정리해 알린다.
5. 모델 패키지를 하나씩 설치한다. 하나가 실패해도 나머지는 계속한다. `-e`를 빼면 설치본이 고정된 복사본으로 바뀌어 이후 코드 수정이 반영되지 않는다.
   ```
   ./.venv/Scripts/python.exe -m pip install -e ".[ml]"
   ./.venv/Scripts/python.exe -m pip install -e ".[stats]"
   ./.venv/Scripts/python.exe -m pip install -e ".[prophet]"
   ```

프록시·인증서·보안 정책 때문에 막히면 **우회하거나 검증을 끄지 않는다**(`--trusted-host`, SSL 검증 해제 금지). 멈추고 에러와 함께 IT 부서에 물어볼 내용(예: 사내 PyPI 미러 주소)을 정리해 알린다.

## 구조
```
src/analysis_library/        패키지 (backtest/ = 모범 모듈, panel/ = 기록 → 패널 집계, quality/ = 품질 점검, eda/ = 탐색 분석)
templates/site/      로더 양식 (저장소 밖으로 복사해서 채움)
tests/               pytest
examples/            가상 데이터 사용 예
docs/                Sphinx API 문서 (docstring에서 자동 생성)
config/              예제 설정 (실제 설정은 저장소 밖)
```

## 개발 기준
**`src/analysis_library/backtest/`가 수준의 기준이다.** 새 모듈을 만들기 전에 이 폴더의 코드·README·`tests/test_backtest.py`를 먼저 읽고 같은 수준으로 만든다. 구조를 정할 때는 `designing-analysis-packages` 스킬을 쓴다.

- 검증된 라이브러리를 먼저 쓴다. 직접 구현하면 레퍼런스 구현과 비교하는 테스트를 넣는다(예: 분할은 scikit-learn `TimeSeriesSplit`과 비교).
- 공개 함수·클래스에는 type hint와 docstring을 쓰고 `__all__`에 올린다. 내부용은 `_`로 시작한다. 새 공개 API는 `docs/`에도 추가한다.
- 입력은 공개 API 경계에서만 검증하고 `analysis_library.exceptions`의 예외로 실패시킨다.
- 바뀔 수 있는 값(컬럼명·지평·계절 길이·모델 파라미터·경로)은 코드에 박지 않고 인자나 설정 파일로 받는다.
- 모듈마다 `README.md`에 방법·수식·가정·한계를 보고서에 인용할 수 있는 수준으로 쓴다.
- 요청받지 않은 기능·추상화는 만들지 않는다. 쓰임이 하나뿐이면 베이스 클래스를 만들지 않는다.
- 새 의존성은 꼭 필요할 때만, 하한·상한을 적어 추가한다. 무거운 것은 선택 설치(extras)로 분리한다.

### 읽기 좋은 코드
처음 보는 사람이 파일을 위에서부터 읽으며 이해할 수 있어야 한다.

- **구조**: 파일 하나는 한 가지 주제, 함수 하나는 한 가지 일만 맡는다. 공개 함수를 위에, 그 함수가 쓰는 내부 함수를 아래에 둔다.
- **이름**: 줄임말 없이, 주석이 없어도 뜻이 통하게 짓는다.
- **docstring**: Google 스타일. 한 줄 요약 → 꼭 필요한 개념 설명 → `Args` / `Returns` / `Raises` → `Examples` 순서로 쓴다. 타입은 type hint에만 적는다. 긴 설명과 수식은 모듈 README에 둔다.
- **예시**: `Examples`는 pytest가 실제로 실행한다. 손으로 확인할 수 있는 작은 숫자를 쓴다.
- **주석**: 코드를 되풀이하지 않고 그렇게 한 이유, 잘못 쓰기 쉬운 경우, 어겼을 때 생기는 문제를 쓴다. 회사 PC에서는 이 저장소의 글만 보고 이어서 작업하므로, 대화에서만 나눈 전제는 주석이나 README에 옮겨 적는다.
- **언어**: 코드 파일(docstring·주석·오류 메시지·설정 파일)은 영어, README와 이 지침은 한국어로 쓴다. docstring 언어는 프로젝트 목적에 따라 사용자가 바꿀 수 있다. 작업을 마칠 때 코드 파일에 한글이 남아 있으면 위치를 알려 주되, 필요해서 넣은 것이면 그대로 둔다.
- **마무리**: README와 함수 이름만 보고 흐름을 설명할 수 있는지 다시 읽어 본다. 안 되면 고친다.

### 마무리 점검
작업을 마치기 전에 모두 통과시킨다.
```
./.venv/Scripts/python.exe -m black .
./.venv/Scripts/python.exe -m ruff check .
./.venv/Scripts/python.exe -m pytest --cov=analysis_library
./.venv/Scripts/python.exe -m sphinx -W -b html docs docs/_build/html
```

## 예측 평가 규율
- 무작위 분할을 쓰지 않는다. 모델 비교는 항상 `run_backtest`를 거친다.
- 계획 데이터는 **예측 시점에 알 수 있었던 버전만** 쓴다(`PlanSource`). 발행 시점 기록이 없으면 피처로 쓰기 전에 사용자에게 알린다.
- 스케일링·인코딩·결측 보간·변수 선택도 origin마다 `history`로만 학습한다.
- 항상 naive, seasonal naive, 현행 계획(`from_column`)과 함께 비교한다.
- 하이퍼파라미터를 고르는 데 쓴 기간의 점수를 최종 성능으로 보고하지 않는다. 마지막 기간을 따로 남긴다.
- 전체 평균만 보지 않고 lead별, 고객군별로도 본다.
- 가상 데이터 결과에는 `synthetic`을 표시하고, 성능으로 보고하지 않는다.
- 예측 단위·시간 입도·지평·대표 지표는 아직 정해지지 않았다. 임의로 고정하지 않는다.

## 실데이터를 처음 받았을 때
모델링 전에 확인하고 사용자에게 보고한다.
1. 행의 단위와 고유 키(`validate_record_key`로 확인, 행 번호를 붙여 만들지 않음), 기간 범위와 누락
2. 출하가 없던 기간이 0으로 있는지, 행 자체가 없는지 (`run_backtest`는 0으로 채워진 행이 필요하다)
3. 계획의 버전·발행 시점 기록 여부와 과거 보관 범위
4. 취소·반품·음수, 단위 혼재, 품목·고객 코드 변경
5. 기간 길이가 backtest에 충분한지 (연간 계절성을 보려면 최소 2년 + 평가 기간)

## 다음 개발 순서 (제안, 착수 전 사용자와 확인)
1. 회사 전용 로더: `templates/site/`를 저장소 밖으로 복사하고 `LOADER_GUIDE.md`를 따른다
2. 품질 점검(`check_quality.py`)과 탐색 분석(`run_eda.py`) 실행
3. 기준선 backtest: naive, seasonal naive, 현행 계획
4. 통계 모델(statsmodels·Prophet) → 피처 + XGBoost 순으로 `Forecaster` 추가
5. 오차 분석: 고객군별, lead별, 월말 집중 구간
