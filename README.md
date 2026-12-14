# 항공전자 명세에서 코드까지: 실행 가이드

가상 소형 관측 로켓의 명세(`spec_pkg/`)를 읽어 검색 지식베이스, 아키텍처, 상태 전이 모델, 비행 코드, 시험을 차례로 만들고, 요구사항 ID로 서로 연결해 검증하는 파이프라인이다. 이 문서는 저장소를 처음 보는 사람이 같은 결과를 다시 만드는 방법을 적는다.

판단과 그 이유는 `docs/REPORT.md`에, 사람 검토 절차는 `docs/REVIEW_PROCEDURE.md`에 있다. 제공 자료와 함께 받은 안내 파일은 `docs/PROVIDED_README.md`로 옮겨 두었다.

## 전체 흐름

```mermaid
flowchart LR
    spec[명세<br/>spec_pkg] --> avspec[avspec<br/>구조화와 검색]
    avspec --> avagent[avagent<br/>LLM 생성]
    avagent --> avreview{avreview<br/>사람 검토}
    avreview -- 통과 --> codegen[avmbd<br/>코드와 시험 생성]
    avreview -- 거부 --> fixes[수정 목록]
    fixes --> avagent
    codegen --> run[avmbd<br/>시험, 시나리오, 폐루프]
    run --> avtrace[avtrace<br/>추적 행렬과 오류 분류]
    avtrace --> aveval[aveval<br/>평가 게이트]
```

| 순서 | 패키지 | 하는 일 | 결과가 놓이는 곳 |
| --- | --- | --- | --- |
| 1 | `avspec` | 명세를 요구사항 ID 단위로 구조화하고, 청크로 나눠 TF-IDF로 검색한다 | `outputs/spec`, `outputs/index`, `outputs/search_dev` |
| 2 | `avagent` | LLM으로 논리 아키텍처, 메시지 흐름, 상태 전이 모델을 만든다. 인용이 근거와 맞지 않는 요소는 버린다 | `outputs/arch`, `outputs/design`, `outputs/model` |
| 3 | `avreview` | 사람이 검토할 대기열을 만들고 검토 현황을 판정한다. 통과해야 4번이 실행된다 | `outputs/review` |
| 4 | `avmbd` | 검토를 마친 모델에서 비행 코드를 생성한다. LLM을 쓰지 않는다 | `generated/` |
| 5 | `avmbd` | 모델에서 시험을 생성해 실행하고, 시나리오와 폐루프로 코드를 돌려 본다 | `generated_tests/`, `outputs/tests`, `outputs/scenarios_dev`, `outputs/closed_loop` |
| 6 | `avtrace` | 요구사항에서 시험까지의 추적 행렬을 만들고, 명세의 충돌과 누락을 찾고, 오류를 유형별로 적는다 | `outputs/trace` |
| 7 | `aveval` | 위 결과를 게이트 기준으로 판정한다 | `outputs/dev` |

## 환경 설정

Python 3.12 이상이 필요하다. `requirements.txt`에 고정한 numpy 2.5.5가 3.12부터 설치된다. 이 저장소의 결과는 Windows 11, Python 3.14.0에서 만들었다.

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

## 실행 순서

위에서 아래로 실행한다. 각 단계는 앞 단계가 만든 폴더를 읽는다.

### 1. 명세 구조화와 검색 (요구사항 1, 2)

```
python -m avspec.parse --input spec_pkg --output outputs/spec
python -m avspec.index --input outputs/spec --output outputs/index
python -m avspec.search --index outputs/index --queries data/queries_dev.jsonl --top-k 5 --output outputs/search_dev
```

만드는 파일은 `outputs/spec/requirements.jsonl`과 `parse_report.json`, `outputs/index/chunks.jsonl`, `outputs/search_dev/retrieval_results.jsonl`과 `retrieval_metrics.json`이다.

### 2. 아키텍처와 상태 전이 모델 (요구사항 3, 6, 7)

```
python -m avagent.arch --config configs/agent.yaml --index outputs/index --llm replay --output outputs/arch
python -m avagent.design --config configs/agent.yaml --arch outputs/arch --spec outputs/spec --llm replay --output outputs/design
python -m avagent.statemodel --config configs/agent.yaml --arch outputs/arch --spec outputs/spec --llm replay --output outputs/model
```

만드는 파일은 `outputs/arch/architecture.json`, `outputs/design/physical_arch.json`과 `message_flow.json`, `outputs/model/state_model.json`과 `model_check.json`이다. 세 폴더 모두 생성 호출 기록 `generation_log.jsonl`을 함께 남긴다.

`avagent.statemodel`은 `docs/REPORT.md`의 충돌 해소 기록 표에서 채택한 값을 읽고, LLM 출력에 `configs/model_fixes.yaml`의 수정 목록을 적용한다.

### 3. 사람 검토 (요구사항 11)

```
python -m avreview.queue --arch outputs/arch --design outputs/design --model outputs/model --policy configs/review_policy.yaml --output outputs/review
python -m avreview.status --output outputs/review
```

만드는 파일은 `outputs/review/review_queue.csv`와 `review_status.json`이다.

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

만드는 파일은 `generated/flight_fsm.py`와 `codegen_manifest.json`이다.

검토 필수 항목이 `pending`이나 `invalid`이면 미완료 ID를 알리고, 출력 폴더를 만들지 않은 채 종료 코드 3으로 끝난다. `--check`는 다시 생성한 것과 현재 파일이 같은지만 본다.

### 5. 시험 생성과 실행, 시나리오, 폐루프 (요구사항 9)

```
python -m avmbd.testgen --model outputs/model --codegen generated --spec outputs/spec --output generated_tests
python -m pytest generated_tests designed_tests -q --junitxml=outputs/tests/junit.xml
python -m avmbd.run_scenarios --codegen generated --scenarios data/scenarios_dev --output outputs/scenarios_dev
python -m avmbd.run_closed_loop --codegen generated --plant plant --scenarios plant/plant_scenarios.json --output outputs/closed_loop
```

만드는 파일은 `generated_tests/`의 시험 파일과 `test_manifest.json`, `outputs/tests/junit.xml`, `outputs/scenarios_dev/scenario_report.json`, `outputs/closed_loop/closed_loop_report.json`이다.

### 6. 추적 행렬, 추적 검사, 오류 분류 (요구사항 4, 5)

```
python -m avtrace.build --spec outputs/spec --arch outputs/arch --model outputs/model --codegen generated --tests generated_tests --test-results outputs/tests/junit.xml --output outputs/trace
python -m avtrace.check --spec outputs/spec --arch outputs/arch --model outputs/model --output outputs/trace
python -m avtrace.classify --spec outputs/spec --search outputs/search_dev --arch outputs/arch --model outputs/model --review outputs/review --output outputs/trace
```

만드는 파일은 `outputs/trace/trace_matrix.csv`, `trace_report.json`, `error_log.csv`다.

### 7. 평가 게이트 (요구사항 10)

```
python -m aveval.evaluate --config configs/dev.yaml --output outputs/dev
```

만드는 파일은 `outputs/dev/eval_metrics.json`과 `eval_run.json`이다. 검색, 열린 고리 시나리오, 폐루프를 다시 실행한 결과도 같은 폴더에 둔다.

### 8. 분석 노트북

```
python -m jupyter nbconvert --to notebook --execute --inplace notebooks/analysis.ipynb
```

`notebooks/analysis.ipynb`는 위 결과를 읽어 검색 적중, 추적 행렬, 오류 유형, 검토 현황, 전이 모델, 폐루프 비행, 평가 게이트를 표로 정리한다.

## 실행 뒤 확인할 값

1번부터 7번까지 실행하면 아래 값이 나와야 한다.

| 확인할 곳 | 나와야 하는 값 |
| --- | --- |
| `avspec.parse`의 출력 | `[Pass]` 8줄, 종료 코드 0 |
| `outputs/search_dev/retrieval_metrics.json` | `queries` 30, `hits` 26 |
| `outputs/model/model_check.json` | `passed` true |
| `outputs/review/review_status.json` | `required` 28, `reviewed` 28, `passed` true |
| `avmbd.codegen --check` | 종료 코드 0 |
| pytest의 마지막 줄 | `56 passed` |
| `outputs/scenarios_dev/scenario_report.json` | `passed_count` 6, `total` 6 |
| `outputs/closed_loop/closed_loop_report.json` | `passed_count` 6, `total` 6, `faulty_detected` true |
| `outputs/trace/trace_report.json`의 `summary` | `conflicts` 3, `unrefined` 4, `interface_mismatches` 3, `uncovered` 2 |
| `outputs/trace/error_log.csv` | 오류 7행 |
| `outputs/dev/eval_metrics.json` | 게이트 5개, `passed` true |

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

아래의 `$`와 `echo $?`는 bash 표기다. 종료 코드는 PowerShell에서는 `$LASTEXITCODE`, cmd에서는 `echo %ERRORLEVEL%`로 본다.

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

   ```
   git status --short
   ```

   위의 실행 순서를 다시 돌렸다면 `outputs/tests/junit.xml`, `outputs/dev/eval_run.json`, `notebooks/analysis.ipynb`가 실행 시각 때문에 바뀌어 있다. `git restore outputs notebooks`로 되돌린다. 이 파일들만 바뀌어도 `eval_run.json`의 `worktree_dirty`가 `true`로 적힌다.

2. 게이트를 실행한다. `eval_data/`가 없으면 종료 코드 2로 끝난다.

   ```
   python -m aveval.evaluate --config configs/eval.yaml --output outputs/eval
   ```

   평가 게이트 6개의 결과가 `outputs/eval/eval_metrics.json`에 생긴다. 추적 행렬, 모델 검사, 시험 연결, 심은 문제의 검출은 저장소에 있는 `outputs/`, `generated/`, `generated_tests/`를 읽고, 검색과 시나리오와 폐루프는 평가용 자료로 다시 실행한다.

3. 변형 명세를 실행한다. 변형 폴더의 파일로 `spec_pkg`의 사본을 덮어쓰고 구조화, 색인, 추적 검사를 코드 변경 없이 다시 실행한다.

   ```
   python -m aveval.evaluate --config configs/eval.yaml --output outputs/challenge --challenge spec_patch:<변형 폴더>
   ```

   결과는 `outputs/challenge/peer_challenge_run.json`과 `trace_report.json`이다. 변형 실행은 모델 없이 명세 수준의 목록만 만든다. 그래서 `base_check_summary`의 `uncovered`는 3으로, 모델까지 넣어 만든 `outputs/trace/trace_report.json`의 2와 다르다.

4. 처음 나온 결과를 바로 커밋한다. 결과를 본 뒤 코드를 고치면 그 뒤의 실행은 새 실험으로 구분한다.

### 제출 전에 한 모의 실행

`outputs/eval_mock/`과 `outputs/challenge_mock/`은 제출 전에 개발용 자료를 `eval_data/` 자리에 복사해 게이트 수와 키 형식만 확인한 결과다. 평가 결과가 아니다. 진짜 평가 결과가 들어갈 `outputs/eval/`, `outputs/challenge/`와 섞이지 않게 출력 폴더를 따로 주었다. 제출 커밋의 `outputs/eval/`에는 `outputs/eval_mock/`과 같은 파일을 복사해 두었다. 평가자가 같은 명령을 실행하면 이 폴더가 평가용 자료의 결과로 덮어쓰인다.

```
python -m aveval.mock --output eval_data
python -m aveval.evaluate --config configs/eval.yaml --output outputs/eval_mock
python -m aveval.evaluate --config configs/eval.yaml --output outputs/challenge_mock --challenge spec_patch:eval_data/challenge_mock
```

모의 실행이 끝나면 `eval_data/`를 지운다. 남겨 두면 평가용 자료와 섞인다.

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

## 용어

| 용어 | 뜻 |
| --- | --- |
| 청크 | 검색 단위로 나눈 명세 한 건 (요구사항, 메시지, 센서, 프로세서) |
| `live`, `replay` | `live`는 LLM을 실제로 부르는 실행이고, `replay`는 기록한 응답만 읽어 같은 결과를 다시 만드는 실행이다 |
| 전이 | 상태 전이 모델에서 한 상태에서 다른 상태로 가는 규칙 하나. ID는 `TR-` 번호다 |
| 열린 고리 시나리오 | 미리 정한 입력 메시지 열을 코드에 넣고 기대 상태, 기대 출력과 견주는 실행 |
| 폐루프 실행 | 코드가 내린 명령으로 비행체 모델(plant)이 움직이고 그 결과가 다시 코드의 입력이 되는 실행 |
| 불변식 | 실행 내내 지켜져야 하는 안전 조건. `avmbd/invariants.py`의 `inv_` 함수다 |
| 게이트 | 단계별 결과를 건수와 기준값으로 판정하는 항목 |
