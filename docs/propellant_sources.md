# HyForge 물성치와 출처 검토

검토일: 2026-09-18. 구현: `propellant_data.py`.

0.5.0의 GOX/N2O/LOX 선택과 N2O 상태별 기준값은 [산화제 출처 문서](oxidizer_sources.md)에 정리했다. 아래 GOX 절은 최초 수정의 근거이며, 현재 프로그램이 GOX만 지원한다는 뜻이 아니다. GOX 회귀 상관식을 다른 산화제에 적용할 때는 별도 검증이 필요하다.

## 계산에 들어가는 값의 의미

- `fuel_h_cal_per_mol`은 **기입한 원소식 1 mol**의 표준 생성 엔탈피다. 단위는 cal/mol이며, 모든 연료 카드의 기준 온도는 298.15 K이다. 1 cal = 4.184 J를 사용한다. 음수의 연소열이나 J/kg 값을 그대로 넣는 항목이 아니다.
- 고분자에서는 원소식과 mol의 정의를 함께 유지해야 한다. 예를 들어 `C 3 H 4 O 2`의 엔탈피를 `C 6 H 8 O 4`에 넣으려면 엔탈피도 두 배가 되어야 한다.
- `fuel_rho_kg_m3`는 질량 보존에 쓰이는 **그레인 벌크 밀도**다. 필라멘트/수지 밀도와 출력물 밀도는 같다고 보장할 수 없다. CEA 카드의 g/cm³ 값은 kg/m³ 값의 1/1000로 동기화한다.
- 회귀식은 `rdot [mm/s] = a × Gox [kg/(m²·s)]^n`이다. 총 연소가스 질량유속이 아닌 산화제 질량유속이다. `a`의 수치는 선택한 단위에 종속된다.
- 기본 회귀율 제한 0–5 mm/s는 이전 설정을 유지한 **수치적 제한**이며, 논문에서 입증된 물성 범위가 아니다. 제한이 적용된 결과는 원래 상관식 결과와 다르다.

## GOX

최초 개편에서 GOX 선택은 RocketCEA `GOX` 카드로 바로잡았다. 공식 카드에는 기체 O₂, 298.15 K, h=0 cal/mol가 명시되어 있다. 기존 `O2` 이름은 액체 O₂, 90.18 K, h=-3102 cal/mol이므로 GOX 입력에 사용할 수 없다. 설치된 RocketCEA의 `input_cards.py`와 공식 문서를 대조했다. [RocketCEA 공식 GOX/O2 카드](https://rocketcea.readthedocs.io/en/latest/propellants.html#gox)

이 프로그램은 산화제 **질량유량을 직접 입력**한다. 탱크 상태, 산화제 밀도에 따른 분사량, 배관 열전달, 감압과 blowdown은 계산하지 않는다. 따라서 GOX 기준 상태 확인이 공급계 모델까지 검증했다는 뜻은 아니다.

## ABS

| 항목 | 수정한 기본값 | 근거/수준 |
|---|---:|---|
| CEA 원소식 | C₃.₈₅H₄.₈₅N₀.₄₃ | 문헌의 가정된 공중합 조성 |
| 생성 엔탈피 | +62.63 kJ/mol = +14,968.93 cal/mol | LOW: 그룹 기여 추정 |
| 밀도 | 1050 kg/m³ | 원료 와이어 명목값; 출력물은 측정 필요 |
| 회귀율 a / n | 0.070 / 0.442 | 조건부: 100% packing 출력 ABS/GOX 실험 |

Whitmore 등의 원 논문은 butadiene:acrylonitrile:styrene 몰분율 50:43:7을 가정하고 생성 엔탈피 +62.63 kJ/mol를 제시한다. 이 조성에서 원소식을 계산하면 C₃.₈₅H₄.₈₅N₀.₄₃이다. 기존 C₁₅H₁₇N/-45,000 cal/mol 조합은 출처를 확인하지 못해 교체했다. **새 값도 사용자의 실제 ABS 등급을 측정한 값이 아니다.** 원 논문의 N₂O 연소 회귀계수는 GOX 모델에 가져오지 않았다. [Whitmore, Peterson & Eilers, 2013, Table 2](https://doi.org/10.2514/1.B34382), [저자 소속 대학의 원문](https://mae-nas.eng.usu.edu/MAE_5540_Web/propulsion_systems/section7/PP_Vol29_No3_May-June_2013.pdf)

회귀식은 Yu 등의 Table 3의 100% packing 시편 값이다. 실험은 GOX 3 g/s, 약 1 MPa, 길이 30 mm의 시편으로 수행되었으며, Section 3.5는 mm/s와 kg/(m²·s)를 사용한다. Section 3.3의 1.05 g/cm³는 **와이어** 밀도이고 출력물에는 공극이 있다. 열화학/회귀 자료의 시편이 서로 다르므로 통합 프리셋을 검증된 단일 재료로 표시하지 않는다. 이전의 45–220 kg/(m²·s) 숫자를 엄밀한 검증 범위로 제시하는 것도 중단했다. [Yu et al., 2022, Sections 2, 3.3–3.5, Table 3](https://doi.org/10.3390/aerospace9110696)

## PLA

| 항목 | 수정한 기본값 | 근거/수준 |
|---|---:|---|
| CEA 원소식 | C₃H₄O₂ | PLA 반복단위 |
| 생성 엔탈피 | -456.10 kJ/mol = -109,010.52 cal/mol | LOW: 문헌의 발열량 기반 추정 |
| 밀도 | 1240 kg/m³ | Ingeo 수지 명목값 |
| 회귀율 a / n | 0.03125 / 0.442 | **UNVERIFIED: 기존 탐색용 임시값** |

NatureWorks 제조사 자료는 Ingeo 여러 등급의 비중을 1.24로 제시한다. 기존 1200 kg/m³를 명목 수지값 1240 kg/m³로 교체하되, 안료/첨가제/공극이 있는 출력물에 그대로 일치한다고 주장하지 않는다. [NatureWorks Ingeo grade overview](https://www.natureworksllc.com/~/media/Technical_Resources/one-pagers/ingeo-resin-grades-brochure_pdf)

EUCASS 2025 논문은 약 18 MJ/kg의 연소열을 사용하여 C₃H₄O₂의 생성 엔탈피를 Hess 법칙으로 -456.10 kJ/mol로 추정한다. 표준상태 CO₂와 액체 H₂O를 생성물로 사용하는 계산이다. 기존 -302 kJ/mol는 저장된 코드에서 RPA 결과에 맞춘 값이라는 설명만 있고 측정 출처가 없어 교체했다. **새 값은 특정 필라멘트의 표준 생성 엔탈피 실측값이 아니며 LOW 등급이다.** [Pedro, Rufino & Gontijo, EUCASS 2025-078, Section 2.3 and Table 2](https://doi.org/10.13009/EUCASS2025-078), [학회 원문](https://www.eucass.eu/component/docindexer/?id=7693&task=download)

PLA 회귀계수 쌍은 신뢰할 수 있는 원 시험 자료를 확인하지 못했다. 탐색 계산의 연속성을 위해 수치는 유지하지만, 항상 미검증 경고를 붙이고 검증된 Gox/O/F 범위를 부여하지 않는다. 새 숫자를 만들어 검증값처럼 제공하지 않는다. 이 프리셋의 성능 수치에는 상당한 모델 불확실성이 남는다.

## Paraffin

| 항목 | 수정한 기본값 | 근거/수준 |
|---|---:|---|
| CEA 원소식 | C₃₂H₆₆ | 순수 n-dotriacontane 대체물 |
| 생성 엔탈피 | -231.3 kcal/mol = -231,300 cal/mol | NIST 고체 자료; 기존 값 유지 |
| 밀도 | 920 kg/m³ | SP-1a 데이터 환산에 사용된 명목값 |
| 회귀율 a / n | 0.488 / 10^0.62 ≈ 0.1170630464 / 0.62 | SP-1a/GOX 평균 상관식의 단위 환산 |
| O/F 권장 구간 | 1.7–2.3 | O/F 보정 없는 상관식 조건 |

NIST는 **고체** n-dotriacontane의 표준 생성 엔탈피를 -231.3 ± 2.1 kcal/mol로 제시한다. 따라서 기존 -231,300 cal/mol는 기체 값의 오용이 아니며 유지한다. 다만 순수 n-C₃₂H₆₆와 상용 파라핀 혼합물은 같은 재료가 아니다. [NIST Chemistry WebBook, condensed-phase data](https://webbook.nist.gov/cgi/cbook.cgi?ID=C544854&Mask=2&Units=CAL)

Karabeyoglu 등의 원 논문 식 (2)는 SP-1a/GOX의 평균 회귀율을 `0.488 × Gox^0.62`로 제시하며 Gox 단위는 g/(cm²·s)이다. 1 g/(cm²·s)=10 kg/(m²·s)이므로 코드의 `a=0.488/10^0.62`가 맞다. O/F 1.7–2.3 밖에서는 논문의 별도 보정식이 필요하다. 기존 1–4 표시는 좁혔다. 최대 **평균** 질량유속 36.9 g/(cm²·s)=369 kg/(m²·s)을 기록하며 초기 질량유속의 최대값과 혼동하지 않는다. 하한은 검증값으로 단정하지 않는다. 밀도 0.92의 원문 단위에는 오식이 있어 질량/체적 관계에 따라 g/cm³로 해석했다. [Karabeyoglu et al., AIAA 2003-1162, Sections 7–8 and Appendix](https://doi.org/10.2514/6.2003-1162), [Stanford 원문](https://stanford.edu/~cantwell/AA284A_Course_Material/AA284A_Resources/Karabeyoglu%20et%20al,%20Scale-up%20Tests%20of%20High%20Regression%20Rate%20Liquifying%20Hybrid%20Rocket%20Fuels%20AIAA-2003-1162.pdf)

열화학은 순수 n-C₃₂H₆₆, 밀도와 회귀식은 SP-1a 자료를 사용하는 **대체 모델**이다. 이 조합을 모든 wax에 대해 검증되었다고 부르지 않는다. 또한 시간 평균 상관식을 각 시간 단계에 적용하는 준정상 근사, 첨가제와 용융층 동반 유입의 영향은 경고에 남긴다.

## 신뢰도 표시와 남은 입력

`thermo_confidence`와 `regression_confidence`를 구분하며, URL과 적용 조건을 UI/결과와 함께 제공한다. HIGH 표시는 출처의 순수 물질에 한정되며 실제 그레인 전체 모델의 인증을 뜻하지 않는다. 물성/상관식의 불확실성은 수치해석 수렴이나 시간 간격 축소로 제거되지 않는다.

실제 등급으로 바꾸려면 원소조성 및 mol 기준에 맞는 생성 엔탈피, 실제 그레인의 벌크 밀도, 해당 GOX 공급/형상 조건의 회귀 데이터가 필요하다. PLA의 미검증 상관식과 ABS/파라핀의 재료 간 대체 가정은 이번 코드 수정으로 측정 데이터가 생긴 것처럼 취급하지 않는다.
