# 로더 작성 가이드

실데이터를 읽어 `analysis_library`가 쓸 수 있는 표 하나로 만드는 절차입니다. 사람과 AI 도구가 함께 봅니다.

## 0. 시작하기
이 폴더를 클론 폴더 **밖**으로 복사한 뒤 복사본에서 작업합니다. `analysis-library` 저장소는 공개이므로 실제 컬럼명, 경로, 데이터를 이 안에 적지 않습니다. 구현 단계별 주의점은 `loader.py`와 `config.toml`의 주석에도 있으니, 채운 뒤에도 지우지 않습니다.

```
작업 폴더/
  analysis-library/  클론한 저장소 (수정하지 않음)
  analysis-work/     이 폴더의 복사본 (여기서 작업)
```

명령은 모두 `analysis-work` 폴더에서 실행합니다. 아래 명령은 Windows 기준입니다. 클론 폴더 이름이 다르면 `analysis-library` 부분을 바꾸고, Windows 외에서는 `.venv/Scripts/python.exe`를 `.venv/bin/python`으로 바꿉니다.

| 파일 | 할 일 |
|---|---|
| `config.toml` | 경로와 컬럼 역할을 채움 |
| `loader.py` | `CONFIG`와 맨 아래 실행 코드는 유지하고 두 함수의 `raise NotImplementedError(...)`를 구현 코드로 교체 |
| `check_loader.py` | 고치지 않고 실행만 함. 형식과 고유 키 검사 |
| `check_quality.py` | 고치지 않고 실행만 함. 데이터 품질 점검 |
| `decisions.md` | 정한 내용을 단계마다 기록 |
| `run_eda.py` | 탐색 분석 실행. 계획이나 선행 변수가 있으면 `load_companions`를 구현 |

`config.toml`은 UTF-8(BOM 없이)로 저장합니다. Windows 경로는 `/`로 구분하거나 작은따옴표로 감쌉니다. `[paths]`의 `extracted`는 복사한 폴더 기준 상대 경로입니다. 두 함수 모두 `CONFIG.parent / config["paths"]["extracted"]`를 사용합니다.

### AI 도구가 지킬 규칙
이 가이드로 작업하는 AI 도구는 아래를 먼저 읽고, 작업 내내 지킵니다.

1. **한 번에 한 단계만 합니다.** 2절의 각 단계 끝에 있는 '멈춤'에서 결과를 보고하고, 사용자가 답하기 전에는 다음 단계를 시작하지 않습니다.
2. **모르는 것은 추측하지 않고 묻습니다.** 컬럼의 뜻, 중복 제거, 빈 값의 처리는 코드로 알아낼 수 없습니다. "아마 ~일 것"이라고 생각되면 물어야 할 때입니다.
3. **검사를 통과시키려고 데이터나 검사 코드를 바꾸지 않습니다.** 오류는 데이터에 문제가 있다는 신호입니다. 5절의 표에서 원인을 찾습니다.
4. **실행하지 않은 것을 했다고 쓰지 않습니다.** 보고에는 실행한 명령과 출력에 나온 숫자를 그대로 적습니다.
5. **결정은 `analysis-work/decisions.md`에 적습니다.** 대화가 끊겨도 이어갈 수 있게 단계마다 파일 안의 표에 한 줄씩 남깁니다. 새 대화를 시작하면 이 파일부터 읽습니다.

보고는 아래 형식을 씁니다. 꺾쇠 안을 채우고, 해당 없는 줄은 "없음"으로 적습니다.

```
[단계] <번호와 이름>
실행한 명령: <명령>
결과: <출력에 나온 건수와 기간>
이상한 점: <번호나 컬럼, 건수>
확인이 필요한 질문: <선택지와 각각의 영향>
```

## 1. 만들어야 할 결과
`load`는 표(DataFrame) **하나**를 돌려줍니다. 어떤 컬럼이 있어야 하는지는 정해져 있지 않고, **역할**만 정해져 있습니다.

| 역할 | 개수 | 조건 |
|---|---|---|
| 고유 키 (`[records]`의 `key`) | 1개 이상 | **필수.** 원본의 한 행을 유일하게 구분하는 번호나 번호의 조합. 빈 값과 중복이 없어야 함 |
| `time` | 1 | 날짜 타입. 문자열이나 파이썬 `date` 객체면 `pd.to_datetime`으로 변환하고, 문자열은 형식(`format`)을 명시(일과 월이 뒤바뀔 수 있음) |
| `target` | 1 | 예측하려는 값. 더할 수 있는 양이고 단위가 하나여야 함(단가, 재고는 안 됨). 숫자 타입. DB에서 온 `Decimal` 객체도 숫자 타입으로 변환 |
| `series` | 1개 이상 | 계열을 나누는 기준. 코드는 문자열로 읽어 앞자리 0을 보존하고, CSV에서는 `NA` 같은 실제 코드가 결측값으로 읽히지 않는지 확인 |
| 그 외 | 자유 | 나중에 쓸 변수. 그대로 두면 됨 |

예를 들어 `load`가 돌려주는 표는 이런 모양입니다. 컬럼 이름과 값은 **설명을 위해 지어낸 것**이므로 그대로 쓰지 않습니다.

| document | line | shipped_on | shipped | product | customer_group |
|---|---|---|---|---|---|
| D00001 | 1 | 2024-01-02 | 40 | P1 | A |
| D00001 | 2 | 2024-01-02 | 25 | P2 | A |
| D00002 | 1 | 2024-01-02 | 40 | P1 | A |

이 표의 고유 키는 `["document", "line"]`입니다. `document`만으로는 1행과 2행이 겹칩니다. `time`은 `shipped_on`, `target`은 `shipped`, `series`는 `["product", "customer_group"]`입니다. 1행과 3행은 날짜, 제품, 고객군, 수량이 모두 같지만 문서 번호가 다르므로 서로 다른 거래입니다. 고유 키가 없으면 이 둘을 중복으로 잘못 지울 수 있습니다.

- `extract`는 원본 행과 고유 키를 함께 저장하고 `load`는 그대로 읽습니다. `key`와 `series`는 컬럼이 하나여도 `["컬럼명"]`처럼 배열로 적습니다.
- `time`, `target`, `series`에는 서로 다른 컬럼을 지정하고 빈 값이 없는지 확인합니다.
- 같은 날짜와 계열이 여러 행이어도 됩니다. `build_panel`이 합산합니다.
- 일·주·월 집계는 로더에서 하지 않습니다. `config.toml`의 `freq`에 일별은 `"D"`, 월요일 시작 주는 `"W-MON"`, 월별은 `"MS"`를 씁니다. 표시는 기간의 첫날입니다. `"W"`는 일요일 시작이므로 주별은 시작 요일을 꼭 확인합니다.

## 2. 작성 순서
**단계마다 결과를 사용자에게 보고하고 확인을 받은 뒤 넘어갑니다.** 컬럼의 뜻은 이름만 보고 정하지 않습니다.

### 1단계. 원본 파악
- **할 일**: 컬럼과 타입은 원본마다 작은 구간(예: 1,000행)만 읽어 확인합니다. 행 수와 날짜의 처음과 끝은 전체를 봐야 알 수 있으므로, 메모리에 한꺼번에 올리지 않고 구합니다. DB라면 `COUNT(*)`, `MIN`, `MAX`를 쓰고, 파일이라면 필요한 컬럼만 나눠 읽습니다.
- **보고**: 원본별 행 수, 컬럼 이름과 타입, 가장 이른 날짜와 늦은 날짜.
- **멈춤**: "이 원본들이 맞는지, 빠진 원본이 있는지" 확인받습니다.

### 2단계. 행의 의미와 고유 키
- **할 일**: 한 행이 무엇인지(주문, 품목, 선적 등) 확인하고, 아래 '고유 키 정하기'에 따라 원본마다 고유 키를 정합니다.
- **보고**: "한 행은 ~이고, 키는 ~입니다"라는 문장과 근거(전체 행 수, 키의 종류 수). 두 수가 같고 빈 키가 없어야 유일한 키입니다. 두 수가 다르면 겹치는 행이 **모든 컬럼까지 같은지** 봅니다. 모두 같으면 키는 맞고 같은 행이 중복 기록됐을 수 있으므로, 키를 바꾸지 않고 4단계에서 처리 방법을 묻습니다. 다른 컬럼이 있으면 키가 부족하거나 수정 이력일 수 있습니다.
- **멈춤**: 행의 의미와 키를 확인받습니다. 키가 부족한데 더할 번호가 원본에 없으면 여기서 작업을 멈춥니다.

### 3단계. 역할 지정
- **할 일**: `time`, `target`, `series` 후보를 근거와 함께 제시하고 사용자가 고릅니다. 집계 단위(`freq`)도 사용자가 정합니다. 정해지면 `config.toml`의 `[records]`, `[schema]`, `[paths]`를 채웁니다.
- **보고**: 날짜나 수량 컬럼이 여러 개면 모두 나열하고 차이를 설명합니다. 예를 들어 주문일, 계획일, 출하일 중 무엇을 고르느냐에 따라 물량이 들어가는 달이 달라집니다.
- **멈춤**: 역할마다 하나씩 확인받습니다. 후보가 하나뿐이어도 묻습니다.

### 4단계. 이상한 값 보고
- **할 일**: 집계하기 전에 빈 값, 중복, 음수, 0, 취소 표시, 섞인 단위를 셉니다. `9999-12-31`처럼 빈 값 대신 넣은 날짜는 날짜 타입으로 변환하기 전에 셉니다. 자료의 기간을 크게 벗어난 과거나 미래의 날짜, 다른 행보다 수십 배 이상 큰 수량, 공백이나 대소문자만 다른 코드도 셉니다. 중복은 2단계에서 확인한 키로 판단합니다.
- **보고**: 종류마다 건수, 비율(분모는 아무것도 빼지 않은 전체 원본 행 수), 처리 방법의 선택지(그대로 두기, 제외하기, 원본 담당자에게 확인하기). 단, 날짜·수량·계열·키의 빈 값과 중복 키는 그대로 두면 7단계에서 멈춥니다. 이때는 제외하기와 원본 확인만 제시하고, 제외하면 빠지는 건수와 물량을 함께 알립니다.
- **멈춤**: 처리 방법은 사용자가 정합니다. 답을 받기 전에는 지우거나 채우지 않습니다. 정해진 규칙과 건수를 `decisions.md`에 적습니다.

### 5단계. 구현과 추출
- **할 일**: `loader.py`의 두 함수에서 `raise NotImplementedError(...)` 줄을 구현 코드로 바꿉니다. 함수 이름, 인자, 주석, 맨 아래 실행 코드는 그대로 둡니다. 먼저 `config.toml`의 `[source]`에 `extract_start`와 `extract_end`를 적어 한두 달만 추출하고, `check_loader.py`가 `OK`로 끝나면 전체 기간으로 넓힙니다. 이 확인에는 7단계의 명령을 미리 쓰며, 5단계에 포함됩니다. `extract`가 두 값을 읽어 기간을 줄이도록 구현합니다. 원본이 작아 전체를 읽어도 몇 초면 끝나면 처음부터 전체로 해도 됩니다.
  ```
  ../analysis-library/.venv/Scripts/python.exe loader.py
  ```
- **정상**: 오류 없이 끝나고 `extracted`에 적은 파일이 생기며, 저장한 행 수가 출력됩니다. 행 수 출력은 `extract`를 구현할 때 넣습니다.
- **다시 실행할 때**: 기간을 넓히거나 원본, 추출 설정, 추출 코드가 바뀌면 다시 실행합니다. `load`는 저장된 결과만 읽으므로, 다시 실행하지 않으면 바꾼 내용이 반영되지 않습니다.
- **멈춤**: 저장한 행 수를 원본의 행 수와 비교해 보고합니다. 차이가 있으면 4단계에서 정한 규칙으로 설명되는지 적습니다.

### 6단계. 기록이 없는 기간의 뜻
- **할 일**: 사용자에게 "어떤 품목의 기록이 어떤 달에 없다면, 출하가 없었던 것인가요, 자료가 빠진 것인가요?"라고 묻습니다. 0으로 채우면 전체 기록의 첫 기간부터 마지막 기간까지 모든 계열에 같은 범위가 적용됩니다. 신규 계열이 생기기 전과 단종된 후도 0이 되는데, 그래도 되는지 함께 묻습니다.
- **함께 보여 줄 것**: 계열별로 빈 기간이 **앞쪽**(늦게 시작), **중간**, **뒤쪽**(일찍 끝남) 중 어디인지 나눠 보여 주면 답하기 쉽습니다. 앞쪽만 비었다면 신규 품목이나 코드 변경, 중간이 비었다면 뜸한 주문이나 자료 누락일 수 있습니다.
- **답이 늦어지면**: `fill_value`를 끈 채로 7~9단계를 진행할 수 있습니다. 이때 Q401~Q405 중 빈 기간 때문에 나온 항목과 그 때문에 생긴 `skipped`는 "답 대기"로 보고하고, 답을 받으면 7단계부터 다시 실행합니다.
- **설정**: 모두 "출하 없음"으로 확인된 경우에만 `config.toml`의 `[panel]`에서 `# fill_value = 0`의 주석을 풉니다. 모르거나 일부만 맞으면 그대로 둡니다.
- **멈춤**: 답을 받고 `decisions.md`에 적습니다.

### 7단계. 로더 검사
- **할 일**: 아래를 실행합니다. `freq`나 `fill_value`만 바꿨다면 추출을 반복하지 않고 이 단계부터 실행합니다.
  ```
  ../analysis-library/.venv/Scripts/python.exe check_loader.py
  ```
- **정상**: 중복 요약표가 먼저 나오고 `OK`로 시작하는 줄이 나옵니다. 아래는 가상 데이터로 실행한 예입니다. 중복 요약표는 일부 열만 옮겼습니다.
  ```
  Q101                        null in key      ok  record           0
  Q102                  identical records      ok  record           0
  Q103         same key, different values      ok  record           0
  Q104         different key, same values  review  record          11

  loaded rows      : 2,634
  panel rows       : 126
  series           : 6
  loaded dates     : 2024-01-02 00:00:00 to 2025-12-31 00:00:00
  panel dates      : 2024-01-01 00:00:00 to 2025-12-01 00:00:00
  loaded total     : 162,552 (compare with the source)
  panel total      : 162,552 (includes filled periods)
  OK: the key is unique and build_panel completed.
  Review Q104 if it is not ok, and verify the dates and totals against the source.
  ```
- **읽는 법**: 예시는 월별(`"MS"`)이므로 `panel dates`가 매달 1일입니다. 6개 계열이 24개월 모두 있으면 144행인데 126행인 것은 기록이 없는 행이 18개라는 뜻입니다. `fill_value`를 켰을 때는 계열 수 × 기간 수와 `panel rows`가 같습니다. `fill_value`를 켜지 않았거나 0으로 채웠다면 `loaded total`과 `panel total`이 같아야 합니다. 소수 수량의 끝자리 반올림 차이는 무시합니다.
- **`OK`가 나오지 않으면**: 마지막 줄의 오류 문구를 5절의 표에서 찾습니다.
- **멈춤**: `loaded rows`, `loaded dates`, `loaded total`을 보고하고, 같은 기간과 조건으로 원본에서 구한 값과 맞는지 확인받습니다.

### 8단계. 품질 점검
- **설정**: `config.toml`의 `[quality.panel]`에서 `min_periods`와 `inactive_periods`의 주석을 풀고, 두 값을 1 이상의 정수로 바꿉니다. 단위는 `freq`의 기간 수입니다. 월별에서 `inactive_periods = 3`은 3개월이고, 일별에서는 3일입니다. 값은 사용자와 정합니다. `[quality.records]`의 예상 기간은 선택 사항이지만, 비워 두면 잘못된 연도를 찾지 못하므로 정하기를 권합니다.
- **할 일**:
  ```
  ../analysis-library/.venv/Scripts/python.exe check_quality.py
  ```
- **정상**: Q201부터 Q406까지의 표와 상태별 개수가 나옵니다. **실행이 끝난 것과 문제가 없는 것은 다릅니다.** `fail`이 있어도 오류 없이 끝나므로 표를 읽어야 합니다.
- **보고**: `ok`가 아닌 행을 모두, 번호, 컬럼, 건수와 단위, `note`까지 적습니다.

  | 상태 | 뜻 | 할 일 |
  |---|---|---|
  | `fail` | 해결해야 함 | 원인을 찾아 보고하고, 처리 방법을 확인받은 뒤 `extract`를 고쳐 5단계부터 다시 |
  | `review` | 정상일 수도 있음 | 건수와 예상 원인을 보고하고 사용자가 판단 |
  | `skipped` | 확인하지 못함 | `note`의 이유를 보고. 문제없다는 뜻이 아님 |

- **번호별 원인과 할 일**은 `../analysis-library/src/analysis_library/quality/README.md`의 8절에 있습니다. Q306은 `review`여도 판단을 보류한 행이 있을 수 있습니다.
- Q401과 Q402는 빈 기간을 채우기 전의 패널로 점검합니다. 6단계에서 수요 0으로 확인해 `fill_value = 0`을 켠 기간은 계속 표시돼도 해결된 것으로 봅니다.
- **멈춤**: 모든 `fail`이 해결되고 `review`와 `skipped`를 사용자가 확인할 때까지 9단계로 가지 않습니다.
- **Q401만 예외입니다.** 일별 자료는 주말만 비어도 Q401이 `fail`입니다. 6단계의 답을 기다리는 중이거나, 출하가 없던 기간으로 확인됐지만 다른 빈 기간 때문에 `fill_value`를 켤 수 없으면, 이유를 `decisions.md`에 적고 9단계로 갈 수 있습니다. 이때 추세, 분해, 자기상관은 건너뛸 수 있습니다. Q401을 없애려고 `fill_value = 0`을 켜지 않습니다.

### 9단계. 탐색 분석
- **설정**: `config.toml`의 `[eda]`를 사용자와 정하고 주석을 풉니다. `season_length`, `max_lag`, `shift_window`, `shift_min_change`, `month_end_days`는 필수입니다. 공휴일(`holidays`)은 선택이지만, 비우면 월말 영업일 계산이 어긋납니다.
- **할 일**: 첫 줄은 필요한 패키지가 있는지 확인하는 명령입니다. 환경 준비에서 `[dev]`로 설치했다면 이미 들어 있어 아무것도 출력되지 않습니다. `ModuleNotFoundError`가 나올 때만 사용자 확인을 받은 뒤 둘째 줄로 설치합니다. 계획이나 선행 변수가 있으면 `run_eda.py`의 `load_companions`를 먼저 구현합니다.
  ```
  ../analysis-library/.venv/Scripts/python.exe -c "import statsmodels, matplotlib, openpyxl"
  ../analysis-library/.venv/Scripts/python.exe -m pip install -e "../analysis-library[stats,report]"
  ../analysis-library/.venv/Scripts/python.exe run_eda.py
  ```
- **정상**: `eda_output` 폴더에 `eda_tables.xlsx`, `eda_summary.md`, `charts/`가 생깁니다. 아래는 가상 데이터로 실행한 예이며, `skipped`가 있어도 오류가 아닙니다.
  ```
  analyses done : 11
  skipped       : demand_types (demand classification requires fill_value=0 for missing periods)
  skipped       : demand_classes (demand classification requires fill_value=0 for missing periods)
  skipped       : demand_levels (demand classification requires fill_value=0 for missing periods)
  skipped       : demand_segments (demand classification requires fill_value=0 for missing periods)
  skipped       : plan_error (no plan given)
  skipped       : plan_error_by_month (no plan given)
  skipped       : drivers (no drivers given)
  files written : 9 in .../eda_output
  ```
- **보고**: 건너뛴 분석과 이유, 요약 md의 '확인할 점' 가운데 사용자의 답이 필요한 것. 이유별로 할 일은 `../analysis-library/src/analysis_library/eda/README.md`의 7절에 있습니다. `skipped`를 없애려고 `fill_value = 0`을 켜지 않습니다. 6단계의 답이 있어야 켤 수 있습니다.
- **해석**: 수치를 읽는 데서 그치고, 원인은 단정하지 않습니다. "월말 비중이 35%"는 결과이고, "월말에 영업이 몰아서 출하한다"는 사용자가 확인할 가설입니다.

### 고유 키 정하기
고유 키가 없으면 다음 단계로 넘어가지 않습니다. 같은 날짜, 품목, 수량의 행이 두 번 나왔을 때 두 번 일어난 거래인지 두 번 기록된 것인지는 키로만 구분할 수 있습니다.

1. 원본에 있는 번호를 씁니다(예: 문서 번호).
2. 하나로 유일하지 않으면 원본 번호를 조합합니다(예: 문서 번호 + 항목 번호).
3. 그래도 유일하지 않으면 멈추고 사용자에게 알립니다. 사용자가 데이터 담당자에게 확인합니다.

작은 구간에서 유일했던 키도 전체 기간에서는 겹칠 수 있습니다. `extract`에서 원본마다 전체 추출 범위의 키를 모아 `validate_record_key`로 검사합니다. 실패하면 오류를 내고 연결·저장 전에 멈춥니다. 사용자가 처리 방법을 정하면 처음부터 다시 검사합니다. 빈 문자열이나 공백이 빈 값을 뜻하면 읽을 때 결측으로 바꿉니다.

**행 번호를 새로 붙여 키로 쓰지 않습니다.** 항상 유일해서 검사는 통과하지만 중복이 숨습니다. 검사를 통과시키려고 수량이나 날짜 같은 값을 키에 계속 더하는 것도 같은 문제를 만듭니다.

`summarize_duplicates`의 결과는 번호와 건수로 보고합니다. 위에서 센 행은 다음 번호에서 제외합니다.

| 번호 | 뜻 | 할 일 |
|---|---|---|
| Q101 | 키가 비어 있음 | 멈추고 원인 확인 |
| Q102 | 모든 값이 같은 행 중 첫 행을 뺀 나머지 | 멈추고 제거 여부를 사용자가 결정 |
| Q103 | 키는 같은데 값이 다른 행 모두 | 멈추고 수정 이력인지, 키를 잘못 골랐는지 확인 |
| Q104 | 키는 다른데 비교 값이 같은 행 중 첫 행을 뺀 나머지 | 정상일 수 있으므로 사용자가 확인 |

## 3. 원본이 여러 개일 때
1. 연결 키와 관계를 먼저 확인합니다. N:M이면 멈추고 원본 행 단위를 유지할 방법을 사용자와 정합니다. `check_join`은 N:M을 지원하지 않으며 `validate="many_to_many"`는 중복을 검사하지 않습니다.
2. 양쪽 키의 타입을 맞춥니다. 긴 문서 번호는 양쪽 모두 처음부터 문자열로 읽습니다. 1:1, N:1, 1:N은 각각 `one_to_one`, `many_to_one`, `one_to_many`를 `analysis_library.quality.check_join`의 `relationship`과 `merge`의 `validate`에 지정합니다. 연결 전에 점검 결과를 보고합니다. `check_join`과 달리 pandas는 결측 키끼리도 연결하므로 Q601·Q602부터 해결합니다.
3. 연결 전후의 행 수와 `target` 합계를 비교합니다. 1:N으로 연결하면 수량이 중복 합산될 수 있습니다. 원본별 키는 `[source]`에 두고, 연결한 결과는 저장 전에 `[records]`의 `key`로 다시 검사합니다. 원본 한 행이 여러 행으로 늘어나면 멈추고 사용자에게 알립니다.
4. 연결되지 않은 행은 버리지 말고 건수와 수량 비중을 보고합니다.

계획은 별도로 보관하고 사용 전에 `analysis_library.quality.check_versions` 결과를 보고합니다. 계획 키에는 대상 기간을 넣고 발행 시점은 뺍니다. 발행 시점 기록이 없으면 예측에 쓰기 전에 사용자에게 알립니다.

## 4. 원본이 클 때
- 전체를 한 번에 읽지 않습니다. DB라면 쿼리에서 컬럼과 기간을 줄이고, 파일이라면 나눠 읽습니다.
- 중간 저장은 Parquet을 권장합니다. 타입이 유지되고 필요한 컬럼만 읽을 수 있습니다. 사용자 확인을 받은 뒤 `../analysis-library/.venv/Scripts/python.exe -m pip install -e "../analysis-library[parquet]"`로 설치합니다.
- 저장할 때는 **원본의 행 단위와 고유 키를 유지합니다.** 크면 쓰지 않는 컬럼부터 줄이고, 그래도 크면 집계하지 말고 어떻게 나눌지 사용자와 정합니다.
- 집계하면 중복과 음수가 합계에 묻힙니다. **2절 4단계의 이상한 값 확인은 집계 전에** 합니다.

### 조각을 합쳐 고유 키 검사하기
아래는 원본 하나를 읽는 `extract(config)`의 예입니다. `read_parts()`는 호출할 때마다 같은 원본과 기간을 처음부터 읽도록 작성합니다. 한 번 다 읽은 CSV 리더는 재사용할 수 없습니다. 모든 조각에 같은 컬럼 타입과 결측 처리 규칙을 적용하고, 식별 코드는 앞자리 0이 사라지지 않게 처음부터 문자열로 읽습니다.

```python
from analysis_library.quality import summarize_duplicates, validate_record_key

key = config["records"]["key"]
target = config["schema"]["target"]
keys = pd.concat((part[key] for part in read_parts()), ignore_index=True)
validate_record_key(keys, key)
```

조각마다 따로 검사하면 조각 사이의 중복을 놓칩니다. 위 검사를 통과한 뒤에만 원본을 다시 읽어 저장합니다. 파일을 나눠 저장해도 `load`는 모든 조각을 합친 표 하나를 반환합니다. 키 전체나 저장된 표가 메모리에 들어가지 않으면 멈추고 사용자에게 알립니다.

### 빈 키나 중복 키로 실패했을 때
추출은 오류로 끝냅니다. 키 컬럼 자체가 없거나 이름이 겹치면 해당 오류를 보고합니다. 수량 컬럼이 없는 참조표는 검증 오류의 건수를 보고합니다.

수량이 있는 원본의 빈 키·중복 키를 조사할 때만 아래 세 단계를 **추출과 별도로** 실행합니다. 위 예시에서 `keys`를 만드는 줄까지 실행한 뒤 아래 코드를 이어서 실행합니다. `extract`의 검사는 그대로 둡니다.

1. 빈 키를 제외하고 전체 기간에서 반복된 키 목록을 만듭니다. `astype(object)`는 pandas 2의 nullable 실수에서 `isna()`가 놓치는 NaN까지 찾기 위해 결측 검사에만 씁니다.
2. 원본을 다시 읽으며 빈 키 행과 반복된 키의 **첫 행을 포함한 모든 행**을 모읍니다. Q102와 Q103을 구분하려면 원본의 모든 컬럼이 필요합니다. `drop_duplicates`는 조회용 키 목록에만 씁니다.
3. 모은 행을 한 번에 요약해 Q101~Q103 건수만 보고하고 멈춥니다. 일부 행의 `target_share`는 전체 기준이 아닙니다. Q104는 사용자가 처리 방법을 정하고 재추출에 성공한 뒤 `check_loader.py`에서 확인합니다.

```python
present = keys[~keys.astype(object).isna().any(axis=1)]
shared = present[present.duplicated(keep=False)].drop_duplicates()

problems = []
for part in read_parts():
    missing = part[key].astype(object).isna().any(axis=1)
    problems.append(part[missing])
    problems.append(part.merge(shared, on=key, how="inner", validate="many_to_one"))

records = pd.concat(problems, ignore_index=True)
summary = summarize_duplicates(records, key, target=target)
print(summary.loc["Q101":"Q103", "n_affected"])
```

## 5. 오류가 났을 때
먼저 오류의 **마지막 줄**을 읽고 아래에서 찾습니다. 표의 `~`는 컬럼 이름이나 숫자가 들어가는 자리입니다.

| 마지막 줄 | 원인 | 할 일 |
|---|---|---|
| `NotImplementedError: Implement ~` | `loader.py`를 아직 채우지 않음 | 5단계로 |
| `ModuleNotFoundError: ... 'analysis_library'` | 다른 파이썬으로 실행했거나 설치하지 않음 | 이 가이드의 명령처럼 `analysis-library/.venv`의 파이썬으로 실행. 그래도 나오면 그 폴더의 `CLAUDE.md`에 있는 환경 준비를 다시 |
| `ModuleNotFoundError: No module named 'tomllib'` | 파이썬이 3.11보다 낮음. 보통 다른 파이썬으로 실행한 경우 | 위와 같음 |
| `ModuleNotFoundError: No module named 'loader'` | 스크립트가 `loader.py`와 다른 폴더에 있음 | `analysis-work`에 있는 스크립트를 실행 |
| `FileNotFoundError` | 추출을 하지 않았거나 경로가 틀림 | `loader.py`를 먼저 실행하고 `[paths]`의 `extracted` 확인 |
| `TOMLDecodeError` | `config.toml`의 문법 오류 | 오류에 나온 줄 확인. 문자열의 따옴표, Windows 경로의 `\`, 파일의 BOM을 확인 |
| `records is missing columns: ~` | 설정의 컬럼 이름이 표에 없음. `TODO`가 남은 경우도 포함 | 표의 실제 컬럼 이름과 대소문자, 앞뒤 공백까지 비교 |
| `key ~ is null in ~ records` | 고유 키에 빈 값이 있음(Q101) | 추출을 멈추고 4절의 '빈 키나 중복 키로 실패했을 때' |
| `key ~ is shared by ~ records` | 고유 키가 겹침(Q102, Q103) | 위와 같음. **중복을 지워서 통과시키지 않음** |
| `~ must be a datetime column` | 날짜가 문자열 등으로 남아 있음 | `load`에서 `pd.to_datetime(..., format=...)`으로 변환 |
| `~ must be a numeric column` | 수량이 문자열이나 `Decimal`임 | 숫자로 변환. 변환되지 않는 값이 있으면 버리지 말고 건수와 함께 보고 |
| `null values found: ~` | 날짜, 수량, 계열에 빈 값이 있음 | 4단계로 돌아가 처리 방법을 확인받음 |
| `missing 2 required keyword-only arguments: 'min_periods' and 'inactive_periods'` | `[quality.panel]`이 아직 주석 처리됨 | 8단계의 설정 |
| `EdaSettings.__init__() missing ~ required positional arguments: ~` | `[eda]`의 필수 설정이 아직 주석 처리됨 | 9단계의 설정 |
| `MemoryError` 또는 실행 중 강제 종료 | 표가 메모리보다 큼 | 4절. 집계해서 줄이지 말고 사용자와 상의 |

표에 없는 오류이거나 **같은 오류가 두 번 고쳐도 계속되면 더 시도하지 않고 멈춥니다.** 실행한 명령, 단계, 오류의 마지막 줄을 보고합니다. 사용자가 말로 전달할 수 있게 오류 이름과 점검 번호 중심으로 짧게 적고, 오류의 마지막 줄에 들어 있는 실제 컬럼명과 값은 `~`로 바꿉니다.

## 6. 하지 말 것
- 사용자가 결정하기 전에 빈 값을 채우거나 이상치·중복을 삭제하기. 월말 급증은 실제 수요일 수 있으므로 이상치로 지우지 않습니다.
- `check_loader.py`와 `check_quality.py`의 출력이나 실데이터를 외부로 보내기. 실제 수치가 들어 있습니다.
- 경로, 접속 정보, 컬럼명, 코드값을 `loader.py`에 직접 쓰기. 비밀번호는 `config.toml`에도 쓰지 않고 환경 변수로 받습니다.
- 나중에 수정된 값을 당시 값처럼 쓰기. 계획은 **발행 시점 컬럼을 남기고 실적과 따로 보관합니다.** 계획의 여러 버전을 한 실적에 연결하면 수량이 중복됩니다.
- `analysis-library` 폴더의 코드를 고치기. 필요하면 증상을 기록해 사용자에게 알립니다.

## 7. 완료 기준
- [ ] `check_loader.py`가 `OK`로 끝난다
- [ ] 사용자가 고유 키를 확인했고, 원본에 있는 번호로 만들었다
- [ ] `check_quality.py`의 `fail`은 해결했고(Q401은 8단계의 예외에 해당하면 이유를 기록), `review`와 `skipped`는 사용자가 확인했다
- [ ] Q104가 `ok`가 아니면 이유를 확인했다
- [ ] `loaded dates`와 `loaded total`을 같은 기간·조건의 원본과 대조했다
- [ ] `panel dates`는 각 기간의 첫날이고, `panel total`과 `loaded total`의 차이가 있으면 이유를 설명할 수 있다
- [ ] 사용자가 컬럼의 역할과 행의 의미를 확인했다
- [ ] 제외하거나 바꾼 데이터의 규칙과 건수, 단계마다 정한 내용이 `decisions.md`에 있다

`OK`는 고유 키에 중복이 없고 `build_panel`이 끝났다는 뜻입니다. **컬럼의 의미, 원본과의 일치, 평가 가능 여부는 검사하지 않습니다.** `run_backtest`는 모든 계열에서 동시에 빠진 기간이 있으면 오류가 나고, 일부 계열에만 없는 행은 평가에서 빠집니다.
