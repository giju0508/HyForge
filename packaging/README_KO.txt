HyForge 0.5.0 — Windows 64비트 ZIP 배포본
패키징 날짜: 2026-09-21

1. 실행 방법
   ZIP 파일을 다운로드한 뒤 마우스 오른쪽 버튼 → 모두 압축 풀기를 선택합니다.
   압축을 푼 HyForge 폴더에서 HyForge.exe를 실행합니다.
   Python이나 별도의 Python 패키지를 설치할 필요가 없습니다.
   계산에는 인터넷 연결이나 계정이 필요하지 않습니다.

2. 반드시 함께 보관할 파일
   HyForge/
     HyForge.exe
     _internal/
     README_KO.txt
     README.md
     CHANGELOG.md
     docs/
     licenses/

   HyForge.exe와 _internal 폴더는 항상 같은 위치에 있어야 합니다.
   ZIP 안에서 바로 실행하거나 EXE 파일만 다른 곳으로 옮기지 마세요.
   바로가기를 만들 때는 HyForge.exe를 대상으로 지정하세요.

3. 기본 사용
   왼쪽 Setup 메뉴에서 입력을 확인하고 Run을 눌러 계산합니다.
   계산 결과는 Performance, Time series, Compare, Data에서 볼 수 있습니다.
   Save setup으로 입력을 JSON 파일에 저장할 수 있습니다.
   결과는 CSV와 JSON 메타데이터로 내보낼 수 있습니다.
   세션 내 비교 기록은 프로그램을 종료하면 사라지므로 필요한 결과를 저장하세요.
   모델의 가정과 적용 범위는 Model evidence와 docs 폴더에서 확인할 수 있습니다.

4. 다른 사람에게 전달할 때
   HyForge-0.5.0-Windows-x64-20260921.zip 파일 전체를 전달하세요.
   함께 제공되는 .zip.sha256 파일은 다운로드한 ZIP의 일치 여부를 확인하는 용도입니다.
   macOS/Linux용 실행 파일은 이 ZIP에 포함되어 있지 않습니다.

5. 실행에 문제가 생길 때
   python314.dll 등 파일 누락 오류: ZIP 전체를 새 폴더에 다시 풀어 보세요.
   전달할 정보: HyForge 버전 0.5.0, Windows 버전, 표시된 오류 메시지.
   제3자 구성 요소의 라이선스는 licenses 및 _internal의 해당 패키지에 있습니다.

이 배포본의 검증 범위는 개발 PC의 회귀 테스트와 압축 해제 후 실행 확인입니다.
Python이 설치되지 않은 별도 Windows PC에서는 아직 검증하지 않았습니다.
