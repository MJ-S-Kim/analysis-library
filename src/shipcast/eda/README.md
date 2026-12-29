# eda: 방법과 가정

각 분석은 모델링 결정으로 이어지는 질문 하나에 답한다. 함수는 표를 돌려주고, 그래프(`plots`)와 보고서(`write_report`)는 그 표를 쓴다. `run_eda`는 가능한 분석을 모두 실행하고, 하지 못한 분석은 `skipped`에 이유를 남긴다.

| 질문 | 함수 | 이어지는 결정 |
|---|---|---|
| 어떤 데이터인가 | `profile_columns` | 정제 대상 |
| 전체 흐름은 어떤가 | `total_by_period`, `find_level_shifts`, `decompose`, `autocorrelation` | 학습 기간, 계절성 반영 |
| 월말에 얼마나 몰리는가 | `monthly_pattern`, `month_end_share` | 총량을 일별로 나눌지, 일별로 바로 예측할지 |
| 그룹은 얼마나 다른가 | `compare_groups`, `by`를 준 월내 분석 | 그룹별 모델 또는 통합 모델 |
| 계열은 얼마나 희소한가 | `classify_demand`, `summarize_demand_types` | 예측 단위 |
| 물량이 몰려 있는가 | `concentration` | 개별로 예측할 대상 |
| 현행 계획은 얼마나 맞는가 | `plan_error` | 넘어야 할 기준선, 보정할 부분 |
| 무엇이 먼저 움직이는가 | `lagged_correlation` | 설명 변수와 시차 |

## 1. 추세, 계절성, 수준 변화
STL로 총량을 $y_t = T_t + S_t + R_t$로 나누고, 강도를 다음과 같이 잰다(Hyndman & Athanasopoulos).

$$F_T=\max\left(0,\,1-\frac{\mathrm{Var}(R)}{\mathrm{Var}(T+R)}\right),\qquad F_S=\max\left(0,\,1-\frac{\mathrm{Var}(R)}{\mathrm{Var}(S+R)}\right)$$

**반복 횟수가 적으면 $F_S$가 부풀려진다.** 계절성이 없는 월별 잡음 36개로 모의실험하면 중앙값이 약 0.4였다. 그래서 `seasonal_strength_limit`가 추세를 뺀 값을 무작위로 섞어 다시 분해하고, 그 95% 분위수를 기준값으로 준다. 강도가 이 값을 넘을 때만 계절성이 있다고 본다. 섞으면 앞뒤 기간의 상관도 사라지므로, 계절성은 없고 상관만 강한 자료도 기준값을 넘을 수 있다. 같은 이유로 계절 성분은 국소 상수로 평활하고 강건 가중치를 쓰지 않는다. 반복이 세 번 정도면 다른 설정은 자료를 그대로 외워 잔차가 0이 될 수 있다.

수준 변화는 각 시점 앞뒤 `window`개 기간의 중앙값을 비교한다. 변화율이 `min_change` 이상인 시점 가운데, 둘로 나눴을 때 중앙값과의 절대 편차 합이 가장 많이 줄어드는 시점을 고르고 `window` 안의 다른 후보는 버린다. 통계적 검정이 아니라 확인할 시점을 찾는 규칙이다. `window`가 한 주기보다 짧으면 계절성을 수준 변화로 잘못 볼 수 있다.

자기상관의 잡음 범위는 $\pm1.96/\sqrt{n}$이다. 추세가 있으면 모든 시차에서 상관이 높게 나온다.

## 2. 월내 분포
달마다 말일의 요일이 다르므로 날짜 대신 **월말까지 남은 영업일** $k$로 맞춘다. $k=0$이 마지막 영업일이다. 휴무일의 물량은 직전 영업일에, 첫 영업일 전이면 첫 영업일에 더한다. 월 $m$의 비중은 $p_{m,k}=y_{m,k}/\sum_j y_{m,j}$이고, 월 합계가 0 이하인 달은 뺀다.

- `holidays`를 주지 않으면 공휴일이 영업일로 세어져 $k$가 어긋난다. 달력이 다른 그룹은 따로 실행한다.
- `run_eda`는 중간에 끊긴 첫 달과 마지막 달을 뺀다. 함수를 직접 쓸 때는 온전한 달만 넣어야 한다.
- `run_eda`의 곡선은 모든 달에 있는 $k$까지만 담는다.

## 3. 수요 유형

$$\mathrm{ADI}=\frac{\text{기간 수}}{\text{수요가 있던 기간 수}},\qquad \mathrm{CV}^2=\left(\frac{\text{수요가 있던 기간의 표준편차}}{\text{수요가 있던 기간의 평균}}\right)^2$$

| | CV² < 0.49 | CV² ≥ 0.49 |
|---|---|---|
| **ADI < 1.32** | `smooth` | `erratic` |
| **ADI ≥ 1.32** | `intermittent` | `lumpy` |

- 기간은 계열의 첫 수요부터 센다. 신규 계열이 희소 계열로 분류되지 않게 하기 위해서다. 중단된 계열은 이후의 0이 포함되어 희소해 보일 수 있다.
- 일 단위에서는 `weekmask`로 휴무일을 빼야 한다. 빼지 않으면 매 영업일 수요가 있어도 ADI가 7/5 = 1.4가 되어 모두 희소 계열로 분류된다.
- 경계값은 문헌의 출발점이다. 집계 단위를 바꿔 비교하고 분포를 보고 조정한다.

## 4. 계획 오차의 분해
계열 $s$, 기간 $t$, 월 $m$에 대해 $e_{s,t}=\text{계획}-\text{실적}$이라 하면

$$\underbrace{\frac{\sum|e_{s,t}|}{\sum|y_{s,t}|}}_{\text{WAPE}}=\underbrace{\frac{\sum_{s,m}\left|\sum_{t\in m}e_{s,t}\right|}{\sum|y_{s,t}|}}_{\text{월 총량 오차}}+\underbrace{\text{나머지}}_{\text{날짜 오차}}$$

월 총량 오차가 크면 계획을 보정하고, 날짜 오차가 크면 일별 배분을 개선한다. 주 단위 패널에서는 주의 첫날이 속한 달로 센다. 월 단위 패널이면 날짜 오차는 항상 0이다. 계획이 없는 행은 빼고 개수를 알린다. 패널에 행이 없는 계획은 `run_eda`에서 비교되지 않는다.

**예측 시점에 있던 계획 버전을 넣어야 한다.** 최종본을 넣으면 오차가 실제보다 작게 나온다.

## 5. 시차 상관
양의 시차는 변수가 출하보다 **먼저** 움직인다는 뜻이다. 추세를 함께 타는 두 변수는 모든 시차에서 상관이 높으므로 기본으로 차분한 값을 비교한다. 여러 시차를 보면 우연히 범위를 벗어나는 값이 나오고, 상관이 인과를 뜻하지도 않는다. 월말 집중처럼 반복되는 패턴이 있으면 그 주기마다 상관이 높게 나온다.

## 6. 보고서 출력
`write_report`는 엑셀 하나, 그래프 PNG, 요약 md를 만든다.

- 그래프는 같은 이름의 시트에 있는 자료로 그린다. 발표 자료에서 편집 가능한 차트로 다시 그릴 수 있다.
- 요약에는 자동으로 계산한 수치와 확인할 점만 담고 해석은 담지 않는다. 문구는 `labels.toml`에서 고친다.
- 그래프의 글자는 영어다. 한글 글꼴이 없는 환경에서 깨지지 않게 하기 위해서다.

## 참고 문헌
- Cleveland, R. B., Cleveland, W. S., McRae, J. E., & Terpenning, I. (1990). STL: A seasonal-trend decomposition procedure based on loess. *Journal of Official Statistics*, 6(1), 3–73.
- Hyndman, R. J., & Athanasopoulos, G. (2021). *Forecasting: Principles and Practice* (3rd ed.). OTexts.
- Syntetos, A. A., Boylan, J. E., & Croston, J. D. (2005). On the categorization of demand patterns. *Journal of the Operational Research Society*, 56(5), 495–503.
