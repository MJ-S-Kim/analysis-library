# analysis-library

데이터 품질 점검부터 탐색 분석, 예측 모델 비교까지 **어느 분석 프로젝트에서나** 쓰는 파이썬 패키지입니다. 컬럼 이름을 정해 두지 않고 역할(시간, 값, 구분 기준)로 받으므로 데이터에 맞춰 코드를 고칠 필요가 없습니다.

- 데이터 품질 점검: 고유 키, 결측과 표기, 날짜와 수량, 표 연결, 계획 버전, 패널
- 탐색 분석: 추세·계절성, 월말 집중, 희소성, 쏠림, 계획 오차를 엑셀·그래프·요약 md로 출력
- 거래 기록을 일·주·월 단위 패널로 집계
- 예측 시점을 한 칸씩 옮기며 반복 평가하는 rolling-origin backtest
- 계획 데이터는 예측 시점에 알려져 있던 버전만 사용
- naive, seasonal naive, 기존 계획을 같은 조건에서 비교

## 설치
Python 3.11 이상이 필요합니다.
```
pip install .             # 핵심 기능 (pandas, numpy)
pip install ".[stats,report]"  # 탐색 분석의 시계열 분해, 그래프, 엑셀 출력
pip install ".[models]"   # scikit-learn, xgboost, statsmodels, prophet 포함
pip install -e ".[dev]"   # 개발용
```

## 사용 예
```python
from analysis_library.backtest import PanelSchema, naive, run_backtest, score, seasonal_naive

schema = PanelSchema(time="month", target="shipped", series=("product",), freq="MS")
predictions = run_backtest(
    panel,
    {"naive": naive(schema), "seasonal": seasonal_naive(schema, season_length=12)},
    schema,
    horizon=3,
    min_train=24,
)
print(score(predictions, by=["lead"]))
```
실데이터를 연결할 때는 [`templates/site/LOADER_GUIDE.md`](templates/site/LOADER_GUIDE.md)를 따라 로더를 작성합니다.

| 모듈 | 하는 일 | 예시 | 방법과 가정 |
|---|---|---|---|
| `quality` | 데이터 품질 점검 | [`quality_synthetic.py`](examples/quality_synthetic.py) | [README](src/analysis_library/quality/README.md) |
| `panel` | 일·주·월 집계 | [`panel_synthetic.py`](examples/panel_synthetic.py) | [README](src/analysis_library/panel/README.md) |
| `eda` | 탐색 분석과 보고서 출력 | [`eda_synthetic.py`](examples/eda_synthetic.py) | [README](src/analysis_library/eda/README.md) |
| `backtest` | 모델 비교 | [`backtest_synthetic.py`](examples/backtest_synthetic.py) | [README](src/analysis_library/backtest/README.md) |

저장소의 데이터는 모두 가상(synthetic)입니다.
