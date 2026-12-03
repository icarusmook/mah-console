# 테스트 공통 설정: 실제 하네스를 읽는 테스트가 사용량 수집기(claude·agy·codex)를 부르지 않게 한다.
import os

os.environ["MAH_USAGE_REFRESH"] = "0"
