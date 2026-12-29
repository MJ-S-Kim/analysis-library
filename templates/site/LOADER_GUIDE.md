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
| `run_eda.py` | 탐색 분석 실행. 계획이나 선행 변수가 있으면 `load_companions`를 구현 |

`config.toml`은 UTF-8(BOM 없이)로 저장합니다. Windows 경로는 `/`로 구분하거나 작은따옴표로 감쌉니다. `[paths]`의 `extracted`는 복사한 폴더 기준 상대 경로입니다. 두 함수 모두 `CONFIG.parent / config["paths"]["extracted"]`를 사용합니다.

## 1. 만들어야 할 결과
`load`는 표(DataFrame) **하나**를 돌려줍니다. 어떤 컬럼이 있어야 하는지는 정해져 있지 않고, **역할**만 정해져 있습니다.

| 역할 | 개수 | 조건 |
|---|---|---|
| 고유 키 (`[records]`의 `key`) | 1개 이상 | **필수.** 원본의 한 행을 유일하게 구분하는 번호나 번호의 조합. 빈 값과 중복이 없어야 함 |
| `time` | 1 | 날짜 타입. 문자열이나 파이썬 `date` 객체면 `pd.to_datetime`으로 변환하고, 문자열은 형식(`format`)을 명시(일과 월이 뒤바뀔 수 있음) |
| `target` | 1 | 예측하려는 값. 더할 수 있는 양이고 단위가 하나여야 함(단가, 재고는 안 됨). 숫자 타입. DB에서 온 `Decimal` 객체도 숫자 타입으로 변환 |
| `series` | 1개 이상 | 계열을 나누는 기준. 코드는 문자열로 읽어 앞자리 0을 보존하고, CSV에서는 `NA` 같은 실제 코드가 결측값으로 읽히지 않는지 확인 |
| 그 외 | 자유 | 나중에 쓸 변수. 그대로 두면 됨 |

- `extract`는 원본 행과 고유 키를 함께 저장하고 `load`는 그대로 읽습니다. `key`와 `series`는 컬럼이 하나여도 `["컬럼명"]`처럼 배열로 적습니다.
- `time`, `target`, `series`에는 서로 다른 컬럼을 지정하고 빈 값이 없는지 확인합니다.
- 같은 날짜와 계열이 여러 행이어도 됩니다. `build_panel`이 합산합니다.
- 일·주·월 집계는 로더에서 하지 않습니다. `config.toml`의 `freq`에 일별은 `"D"`, 월요일 시작 주는 `"W-MON"`, 월별은 `"MS"`를 씁니다. 표시는 기간의 첫날입니다. `"W"`는 일요일 시작이므로 주별은 시작 요일을 꼭 확인합니다.

## 2. 작성 순서
**단계마다 결과를 사용자에게 보고하고 확인을 받은 뒤 넘어갑니다.** 컬럼의 뜻은 이름만 보고 정하지 않습니다.

1. **원본 파악**: 원본별 행 수, 컬럼, 타입, 기간을 작은 구간만 읽어 확인합니다.
2. **행의 의미 확인**: 한 행이 무엇인지(주문, 품목, 선적 등), 아래 '고유 키 정하기'에 따라 원본마다 고유 키를 정합니다.
3. **역할 지정**: `time`, `target`, `series` 후보와 근거를 제시하고 사용자가 고릅니다. 날짜나 수량 컬럼이 여러 개면 차이를 설명합니다. 집계 단위(`freq`)도 사용자가 정합니다.
4. **이상한 값 보고**: 빈 값, 중복, 음수, 취소 표시, 섞인 단위를 건수로 보고합니다. `9999-12-31`처럼 빈 값 대신 넣은 날짜는 날짜 타입으로 변환하기 전에 셉니다. 중복은 2단계에서 확인한 원본 행의 키로 판단합니다. 처리 방법은 사용자가 정합니다.
5. **구현과 추출**: 작은 기간으로 먼저 시험합니다. `../analysis-library/.venv/Scripts/python.exe loader.py`로 `extract`를 실행해 결과를 저장합니다. 전체 기간으로 넓히거나 원본, 추출 설정, 추출 코드가 바뀌면 다시 실행합니다. `load`는 저장된 결과만 읽습니다.
6. **기록이 없는 기간의 뜻 확인**: 전체 기록의 첫 기간부터 마지막 기간까지 모든 계열에 같은 범위를 적용합니다. 신규 계열이 생기기 전이나 단종 후까지 포함해, 기록이 없는 기간을 모두 수요 0으로 봐도 되는지 사용자에게 묻습니다. 확인된 경우에만 `config.toml`의 `fill_value = 0` 주석을 풉니다.
7. **검사**: `../analysis-library/.venv/Scripts/python.exe check_loader.py`를 실행합니다. `freq`나 `fill_value`만 바꿨다면 추출을 반복할 필요 없이 이 단계부터 실행합니다.
8. **품질 점검**: `config.toml`의 `[quality.panel]`에서 두 줄의 주석을 풀고 두 값 모두 집계 단위에 맞춰 1 이상의 정수로 바꿉니다. `[quality.records]`의 예상 기간과 그룹은 선택 사항입니다. `../analysis-library/.venv/Scripts/python.exe check_quality.py`를 실행합니다.
   - `ok`가 아닌 항목의 번호, 컬럼, 건수와 단위를 보고합니다. `note`가 있으면 함께 보고합니다. `skipped`는 확인하지 못했다는 뜻입니다. Q306은 `review`여도 판단을 보류한 행이 있을 수 있습니다. 번호의 뜻은 `../analysis-library/src/analysis_library/quality/README.md`에 있습니다.
   - Q401과 Q402는 빈 기간을 채우기 전의 패널로 점검합니다. 6단계에서 수요 0으로 확인해 `fill_value = 0`을 켠 기간은 계속 표시돼도 해결된 것으로 봅니다.
9. **탐색 분석**: `config.toml`의 `[eda]`를 사용자와 정하고 `../analysis-library/.venv/Scripts/python.exe -m pip install -e "../analysis-library[stats,report]"`로 필요한 패키지를 설치한 뒤 `../analysis-library/.venv/Scripts/python.exe run_eda.py`를 실행합니다. `eda_output`에 엑셀, 그래프, 요약 md가 생깁니다. 건너뛴 분석이 있으면 이유와 함께 보고합니다.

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
- 중간 저장은 Parquet을 권장합니다. 타입이 유지되고 필요한 컬럼만 읽을 수 있습니다. `../analysis-library/.venv/Scripts/python.exe -m pip install -e "../analysis-library[parquet]"`로 설치합니다.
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

## 5. 하지 말 것
- 사용자가 결정하기 전에 빈 값을 채우거나 이상치·중복을 삭제하기. 월말 급증은 실제 수요일 수 있으므로 이상치로 지우지 않습니다.
- `check_loader.py`와 `check_quality.py`의 출력이나 실데이터를 외부로 보내기. 실제 수치가 들어 있습니다.
- 경로, 접속 정보, 컬럼명, 코드값을 `loader.py`에 직접 쓰기. 비밀번호는 `config.toml`에도 쓰지 않고 환경 변수로 받습니다.
- 나중에 수정된 값을 당시 값처럼 쓰기. 계획은 **발행 시점 컬럼을 남기고 실적과 따로 보관합니다.** 계획의 여러 버전을 한 실적에 연결하면 수량이 중복됩니다.
- `analysis-library` 폴더의 코드를 고치기. 필요하면 증상을 기록해 사용자에게 알립니다.

## 6. 완료 기준
- [ ] `check_loader.py`가 `OK`로 끝난다
- [ ] 사용자가 고유 키를 확인했고, 원본에 있는 번호로 만들었다
- [ ] `check_quality.py`의 `fail`은 해결했고, `review`와 `skipped`는 사용자가 확인했다
- [ ] Q104가 `ok`가 아니면 이유를 확인했다
- [ ] `loaded dates`와 `loaded total`을 같은 기간·조건의 원본과 대조했다
- [ ] `panel dates`는 각 기간의 첫날이고, `panel total`과 `loaded total`의 차이가 있으면 이유를 설명할 수 있다
- [ ] 사용자가 컬럼의 역할과 행의 의미를 확인했다
- [ ] 제외하거나 바꾼 데이터가 있으면 규칙과 건수가 기록되어 있다

`OK`는 고유 키에 중복이 없고 `build_panel`이 끝났다는 뜻입니다. **컬럼의 의미, 원본과의 일치, 평가 가능 여부는 검사하지 않습니다.** `run_backtest`는 모든 계열에서 동시에 빠진 기간이 있으면 오류가 나고, 일부 계열에만 없는 행은 평가에서 빠집니다.
