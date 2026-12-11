# 항공전자 명세에서 코드까지: 실행 가이드

가상 소형 관측 로켓의 명세(`spec_pkg/`)를 읽어 검색 지식베이스, 아키텍처, 상태 전이 모델, 비행 코드, 시험을 차례로 만들고, 요구사항 ID로 서로 연결해 검증하는 파이프라인이다. 이 문서는 저장소를 처음 보는 사람이 같은 결과를 다시 만드는 방법을 적는다.

판단과 그 이유는 `docs/REPORT.md`에, 사람 검토 절차는 `docs/REVIEW_PROCEDURE.md`에 있다. 제공 자료와 함께 받은 안내 파일은 `docs/PROVIDED_README.md`로 옮겨 두었다.

## 환경 설정

Python 3.11 이상이 필요하다. 이 저장소의 결과는 Windows 11, Python 3.14.0에서 만들었다.

```
python -m venv .venv
.venv\Scripts\activate          # macOS, Linux: source .venv/bin/activate
pip install -r requirements.txt
```

분석 노트북을 실행하려면 Jupyter를 따로 설치한다.

```
pip install notebook
```

아래 명령어는 모두 저장소 최상위에서 실행한다.

### LLM

- `--llm replay`는 `llm_cache/`에 기록한 응답만 읽는다. LLM을 부르지 않으므로 계정이나 키가 필요 없다. 이 문서의 실행 순서는 모두 `replay`다.
- `--llm live`는 LLM을 새로 부르고 응답을 `llm_cache/`에 기록한다. 모델은 `configs/agent.yaml`의 `claude-opus-5-5`(effort `low`)이다.
- LLM 호출은 `avagent/llm.py`의 `call_llm` 함수 하나에서만 한다. 이 함수는 파이썬 패키지 대신 Claude Code CLI의 비대화 모드(`claude -p`)를 실행한다. 그래서 `requirements.txt`에 LLM 클라이언트 패키지가 없다. `live`로 실행하려면 Claude Code를 설치하고 로그인해 둔다. 저장소에는 키가 없다.
- `replay`에서 기록에 없는 프롬프트를 만나면 LLM을 부르지 않고 종료 코드 2로 끝난다.

## 담당

개인으로 진행했다. 담당자, 검토자, 판단 기록 담당이 모두 한 사람이다.

| 패키지 | 하는 일 | 담당자 | 검토자 |
| --- | --- | --- | --- |
| `avspec` | 명세 구조화, 청크, TF-IDF 검색 | thekim123 | thekim123 |
| `avagent` | LLM 호출 경계, 논리 아키텍처, 물리 아키텍처와 메시지 흐름, 상태 전이 모델 | thekim123 | thekim123 |
| `avtrace` | 추적 행렬, 충돌과 누락과 불일치 검사, 오류 유형 분류 | thekim123 | thekim123 |
| `avreview` | 검토 대기열, 검토 기록, 검토 현황 | thekim123 | thekim123 |
| `avmbd` | 안전 속성, 코드 생성, 시험 생성, 시나리오와 폐루프 실행 | thekim123 | thekim123 |
| `aveval` | 평가 게이트, 변형 명세 실행 | thekim123 | thekim123 |

- 판단 기록(`docs/REPORT.md`, `docs/REVIEW_PROCEDURE.md`) 담당: thekim123
- LLM 생성물의 검토자(`outputs/review/review_records.csv`의 `reviewer`): thekim123. 생성 호출의 실행자와 검토자가 같은 사람이라 `configs/review_policy.yaml`의 `reviewer_must_differ`를 `false`로 두었다. 이유와 한계는 `docs/REVIEW_PROCEDURE.md`의 검토자 규칙 절에 있다.

## 실행 순서

위에서 아래로 실행한다. 각 단계는 앞 단계가 만든 폴더를 읽는다.

### 1. 명세 구조화와 검색 (요구사항 1, 2)

```
python -m avspec.parse --input spec_pkg --output outputs/spec
python -m avspec.index --input outputs/spec --output outputs/index
python -m avspec.search --index outputs/index --queries data/queries_dev.jsonl --top-k 5 --output outputs/search_dev
```

### 2. 아키텍처와 상태 전이 모델 (요구사항 3, 6, 7)

```
python -m avagent.arch --config configs/agent.yaml --index outputs/index --llm replay --output outputs/arch
python -m avagent.design --config configs/agent.yaml --arch outputs/arch --spec outputs/spec --llm replay --output outputs/design
python -m avagent.statemodel --config configs/agent.yaml --arch outputs/arch --spec outputs/spec --llm replay --output outputs/model
```

`avagent.statemodel`은 `docs/REPORT.md`의 충돌 해소 기록 표에서 채택한 값을 읽고, LLM 출력에 `configs/model_fixes.yaml`의 수정 목록을 적용한다.

### 3. 사람 검토 (요구사항 11)

```
python -m avreview.queue --arch outputs/arch --design outputs/design --model outputs/model --policy configs/review_policy.yaml --output outputs/review
python -m avreview.status --output outputs/review
```

`outputs/review/review_records.csv`는 검토자가 직접 채우는 파일이다. 저장소에 검토를 마친 기록이 들어 있으므로 다시 만들 필요가 없고, 지우면 안 된다. 검토 행을 더할 때는 해시와 시각을 채워 주는 도우미를 쓴다.

```
python -m avreview.record --output outputs/review --reviewer <이름> --verdict accept --error-type 없음 --note "<본 것>" TR-05 TR-09
```

산출물이 바뀌면 해시가 달라져 그 산출물의 이전 검토는 현황에 세지 않는다.

### 4. 코드 생성 (요구사항 8)

```
python -m avmbd.codegen --model outputs/model --flow outputs/design --review outputs/review --output generated
python -m avmbd.codegen --model outputs/model --flow outputs/design --review outputs/review --output generated --check
```

검토 필수 항목이 `pending`이나 `invalid`이면 미완료 ID를 알리고, 출력 폴더를 만들지 않은 채 종료 코드 3으로 끝난다. `--check`는 다시 생성한 것과 현재 파일이 같은지만 본다.

### 5. 시험 생성과 실행, 시나리오, 폐루프 (요구사항 9)

```
python -m avmbd.testgen --model outputs/model --codegen generated --spec outputs/spec --output generated_tests
python -m pytest generated_tests designed_tests -q --junitxml=outputs/tests/junit.xml
python -m avmbd.run_scenarios --codegen generated --scenarios data/scenarios_dev --output outputs/scenarios_dev
python -m avmbd.run_closed_loop --codegen generated --plant plant --scenarios plant/plant_scenarios.json --output outputs/closed_loop
```

### 6. 추적 행렬, 추적 검사, 오류 분류 (요구사항 4, 5)

```
python -m avtrace.build --spec outputs/spec --arch outputs/arch --model outputs/model --codegen generated --tests generated_tests --test-results outputs/tests/junit.xml --output outputs/trace
python -m avtrace.check --spec outputs/spec --arch outputs/arch --model outputs/model --output outputs/trace
python -m avtrace.classify --spec outputs/spec --search outputs/search_dev --arch outputs/arch --model outputs/model --review outputs/review --output outputs/trace
```

### 7. 평가 게이트 (요구사항 10)

```
python -m aveval.evaluate --config configs/dev.yaml --output outputs/dev
```

### 8. 분석 노트북

```
python -m jupyter nbconvert --to notebook --execute --inplace notebooks/analysis.ipynb
```

`notebooks/analysis.ipynb`는 위 결과를 읽어 검색 적중, 추적 행렬, 오류 유형, 검토 현황, 전이 모델, 폐루프 비행, 평가 게이트를 표로 정리한다.

## 재현 확인

커밋한 저장소를 빈 폴더에 풀고 `outputs/`(검토 기록 `review_records.csv`만 남김), `generated/`, `generated_tests/`를 지운 다음 1번부터 7번까지 실행했다. 모든 명령이 종료 코드 0으로 끝났고, 만들어진 파일은 아래 세 가지를 빼면 저장소의 것과 내용이 같았다.

| 파일 | 다른 이유 |
| --- | --- |
| `outputs/tests/junit.xml` | 실행 시각과 걸린 시간이 들어 있다 |
| `outputs/dev/eval_run.json` | 실행 시각과 Git commit이 들어 있다 |
| `outputs/arch/live_run.json`, `outputs/design/live_run.json`, `outputs/model/live_run.json` | `--llm live`로 실행할 때만 만든다 |

`outputs/arch_live2/`, `outputs/llm_cache_live2/`, `outputs/live_check.json`은 `live`를 한 번 더 실행해 두 실행의 구조가 얼마나 같은지 본 기록이다. `replay`로는 다시 만들지 않는다.

```
python -m avagent.livecheck --runs outputs/arch outputs/arch_live2 --output outputs/live_check.json
```

## `python -m avspec.parse`의 실행 결과

정상 명세.

```
$ python -m avspec.parse --input spec_pkg --output outputs/spec
[Pass] 파일 읽힘: 5개 모두 읽힘
[Pass] ID 고유성: 중복 0개
[Pass] 부모 연결: 존재하지 않는 부모 0개
[Pass] type 값: 다섯 가지 이외의 값 0개
[Pass] verify_method 값: 세 가지 이외의 값 0개
[Pass] 메시지 필드: 단위나 범위가 없는 필드 0개
[Pass] 센서 주기: 프레임 주기의 정수배가 아닌 센서 0개
[Pass] counts con=12 sys=16 srs=48 messages=10 sensors=4
$ echo $?
0
```

오류를 심은 명세. 검사 항목이 하나라도 `[Fail]`이면 종료 코드가 1이다.

```
$ python -m avspec.parse --input spec_pkg_invalid --output outputs/spec_invalid
[Pass] 파일 읽힘: 5개 모두 읽힘
[Fail] ID 고유성: 중복 1개 (SRS-012)
[Fail] 부모 연결: 존재하지 않는 부모 1개 (SRS-020 -> SYS-099)
[Fail] type 값: 다섯 가지 이외의 값 1개 (SRS-034: hazard)
[Pass] verify_method 값: 세 가지 이외의 값 0개
[Fail] 메시지 필드: 단위나 범위가 없는 필드 1개 (BATT_DATA.voltage_v: unit 없음)
[Pass] 센서 주기: 프레임 주기의 정수배가 아닌 센서 0개
[Pass] counts con=12 sys=16 srs=48 messages=10 sensors=4
$ echo $?
1
```

## 평가용 자료로 실행하기 (요구사항 10, 12)

`eval_data/`는 평가자가 넣는 폴더이고 `.gitignore`에 있어 저장소에 올라가지 않는다. `configs/eval.yaml`이 읽는 것은 다음과 같다.

```
eval_data/
|-- queries_eval.jsonl
|-- scenarios_eval/
|-- plant_eval/        (plant_scenarios.json, faulty_fsm.py)
`-- answer_key.json
```

1. 작업 폴더에 커밋하지 않은 변경이 없는지 확인한다. `aveval.evaluate`는 평가용 자료를 읽기 전에 코드의 Git commit을 `eval_run.json`에 적는다.
2. 게이트를 실행한다. `eval_data/`가 없으면 종료 코드 2로 끝난다.

   ```
   python -m aveval.evaluate --config configs/eval.yaml --output outputs/eval
   ```

3. 변형 명세를 실행한다. 변형 폴더의 파일로 `spec_pkg`의 사본을 덮어쓰고 구조화, 색인, 추적 검사를 코드 변경 없이 다시 실행한다.

   ```
   python -m aveval.evaluate --config configs/eval.yaml --output outputs/challenge --challenge spec_patch:<변형 폴더>
   ```

4. 처음 나온 결과를 바로 커밋한다. 결과를 본 뒤 코드를 고치면 그 뒤의 실행은 새 실험으로 구분한다.

`outputs/eval_mock/`과 `outputs/challenge_mock/`은 제출 전에 개발용 자료를 `eval_data/` 자리에 복사해 게이트 수와 키 형식만 확인한 결과다. 평가 결과가 아니다. 모의 자료는 아래 명령으로 다시 만든다.

```
python -m aveval.mock --output eval_data
```

## 제공 자료 사용 방식

- `spec_pkg/`, `spec_pkg_invalid/`, `data/`, `plant/`는 받은 그대로 최상위에 두었고 고치지 않았다.
- `plant/plant.py`와 `plant/faulty_fsm.py`는 `--plant`와 `--scenarios`로 받은 경로에서 파일로 불러온다. 결함 변형은 시나리오 파일과 같은 폴더의 `faulty_fsm.py`를 쓰므로, 평가용 plant 폴더를 넘기면 그 폴더의 결함 변형으로 실행한다.
- `data/queries_dev.jsonl`은 검색 적중을 세는 데, `data/scenarios_dev/`는 열린 고리 시나리오의 기대값으로 쓴다.
- `출력_규격.md`의 파일 이름과 키는 그대로 따랐다.
- `generated/`와 `generated_tests/`는 손으로 고치지 않는다. 고칠 것이 있으면 모델(`configs/model_fixes.yaml`)이나 생성기(`avmbd/codegen.py`, `avmbd/testgen.py`)를 고쳐 다시 생성한다. 직접 작성한 시험은 `designed_tests/`에 있다.

## 폴더

| 폴더 | 내용 |
| --- | --- |
| `avspec/`, `avagent/`, `avtrace/`, `avreview/`, `avmbd/`, `aveval/` | 파이프라인 패키지 6개 |
| `configs/` | `agent.yaml`, `review_policy.yaml`, `model_fixes.yaml`, `dev.yaml`, `eval.yaml` |
| `designed_tests/` | 직접 작성한 요구 기반 시험 |
| `notebooks/` | 분석 노트북 |
| `outputs/` | 단계별 출력 |
| `llm_cache/` | 기록한 LLM 응답 |
| `generated/`, `generated_tests/` | 모델에서 생성한 코드와 시험 |
| `docs/` | `REPORT.md`, `REVIEW_PROCEDURE.md`, 제공 자료 안내 `PROVIDED_README.md` |
| `spec_pkg/`, `spec_pkg_invalid/`, `data/`, `plant/`, `출력_규격.md` | 제공 자료 |
