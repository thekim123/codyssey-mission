"""시나리오 실행과 폐루프 실행이 함께 쓰는 것: 생성 코드와 제공 plant 를 파일 경로로 불러온다."""
import importlib.util
from pathlib import Path


def load_module(path, name):
    """파일 경로로 모듈을 불러온다. 모듈 검색 경로를 건드리지 않으므로 같은 이름의 다른 파일과 섞이지 않는다."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"{path} 가 없다")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_fsm_class(codegen_dir):
    """--codegen 폴더의 flight_fsm.py 에서 FlightFsm 클래스를 불러온다."""
    return load_module(Path(codegen_dir) / "flight_fsm.py", "avmbd_generated_flight_fsm").FlightFsm
