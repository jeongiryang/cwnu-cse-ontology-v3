# 공개 시연 운영

학생은 Cloudflare 주소에서 질문을 보내고 한국어 답변을 WebSocket으로 받는다. 엑셀은 같은 주소에 업로드한다. 연구실의 운영 앱이 기존과 같은 대화·성적표와 모델 대기열을 사용한다. 학점·과목 판정 결과는 기록하고 업로드 원본 파일은 보관하지 않는다. 판정 세션은 최대 128건이며 30분간 유효하다. [현재 Cloudflare 주소로 이동](https://jeongiryang.github.io/cwnu-handbook-demo/cloudflare.html)

Cloudflare Quick Tunnel은 프로세스를 새로 시작하면 이름이 바뀐다. 연구실 서비스가 새 주소에서 운영 빌드의 학생 화면과 API를 확인한 뒤 북마크를 갱신한다. 브라우저는 북마크를 열 때 최신 주소를 조회한다. 운영 서버의 실제 제품 커밋이 바뀌면 Cloudflare 화면도 해당 릴리스를 사용한다. GitHub Pages와 ngrok은 별도 예비 접속 경로다. [Cloudflare의 주소·동시 요청 한도](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/) · [예비 접속](https://jeongiryang.github.io/cwnu-handbook-demo/)

학교가 공개한 615쪽 PDF와 그래프 원본의 SHA-256이 일치한다. 학생 화면은 학내 원문으로 바로 연결하며, 19쪽 발췌본은 대응하는 원본 쪽으로 연결한다. 대응을 확인하지 못한 페이지는 연구실 보관본을 연다. 6,207건 전수검사는 연구실 내부 주소로 실행한다. [학교 공식 PDF](https://www.changwon.ac.kr/common/nttPdfView.do?fileKey=fd6e24ce242bc279a9e26b4daa77a1fc&rs=)

운영 HTTPS 연결은 `bash ops/demo/install-cloudflare.sh`로 설치한다. 공개 터널은 `127.0.0.1:19949`의 학생용 서비스에만 연결한다. 이 서비스는 운영 웹에 질의와 성적표를 전달한다. 새 제품은 대기 중인 운영 소켓에서 기존 성적표 두 건과 실제 한국어 답변을 점검한 후 전환한다. 외부 주소에서 두 판정을 다시 확인하며, 전환 후 검증에 실패하면 직전 제품을 복원한다.

사용자가 중지를 요청할 때까지 공개 주소를 운영한다. 연구실 내부의 개발 주소는 `http://127.0.0.1:19939`이다. 운영 답변·질의 모델은 GPU 0, 개발 답변·질의 모델은 GPU 1~3을 사용한다. 운영 웹은 19929, 답변 모델은 19986, 질의 모델은 19984, 그래프는 19790 포트에 연결한다. 개발 웹은 각각 19939, 18986, 19804, 19791 포트를 사용한다. 환경마다 모델 대기열과 대화·성적표 저장소가 독립적이다.

전수검사 중에도 공개 버전이 요청을 받는다. 기존 6,207건과 별도 400건의 검토가 끝나면 해당 커밋을 같은 공개 주소에 반영한다. 중앙값 또는 95백분위가 이전보다 20% 이상 늘고 증가량이 첫 글자 0.25초 또는 완료 0.5초 이상이면 원인을 검토하고 다시 측정한다. 배포 명령은 `bash ops/demo/activate-slot.sh public <커밋>`이다. 개발은 첫 인자로 `development`를 지정한다. 새 프로세스에서 편람·모델·학생 화면을 확인한 뒤 소켓 연결 대상을 원자적으로 전환한다. 이전 프로세스는 이미 시작된 응답을 마치고 종료한다. 같은 환경의 대화와 성적표는 버전을 넘어서 이어진다. `main`을 추적하던 이전 배포 타이머는 중지 상태를 유지한다.

실제 채팅은 서버의 `private/university-2026/public-rollout/traffic/{public,development}/traffic.sqlite3`에 보관한다. `requests`에는 환경, 제품 커밋, 요청 ID, UTC 접수 시각, 원질문, 전송한 답변, 첫 글자·완료 시간 및 조회 기록이 담긴다. 스트리밍 오류나 중단은 별도 상태로 남고, 대화와 첨부의 식별자는 환경별 키로 가명 처리한다. 성적표는 계산 결과를 기록한다. 두 환경의 질문을 시점별로 대조할 수 있는 비공개 사본은 `python ops/demo/export-traffic.py <traffic 디렉터리> <새 SQLite 파일>`로 만든다.

앱과 HTTPS 터널은 종료 시 자동 재시작한다. 10분마다 내부·공개 주소, Neo4j 편람과 모델 식별자를 확인한다. 연속 두 번 실패하면 해당 연구실 서비스를 재시작하고, 반복 복구 사이에는 최소 30분의 간격을 둔다. 게이트웨이 단독 장애는 별도 기록한다. 서버 부팅 때는 systemd linger로 웹·그래프·모델·터널이 로그인 없이 기동한다.

공개 버전의 답변 서버를 기동하면 27B가 GPU에 올라 있는지 확인한다. 메모리가 비어 있으면 편람 챗봇과 동일한 실행 설정으로 모델을 미리 읽는다. 상태 검사에서도 메모리에서 빠진 모델을 다시 올린다. [Ollama 모델 사전 로딩](https://docs.ollama.com/faq#how-can-i-preload-a-model-into-ollama-to-get-faster-response-times)

```sh
systemctl --user status cwnu-demo-qualified-publish.path cwnu-demo-web cwnu-demo-cloudflare cwnu-demo-cloudflare-edge
systemctl --user list-timers 'cwnu-demo-*'
journalctl --user -u cwnu-demo-qualified-publish -u cwnu-demo-health -n 30
```

서버 전용 디렉터리는 `~/projects/cwnu-cse-ontology-v3/demo`이다. `private/`에는 전용 DB 인증, 읽기 전용 배포 키, 확인한 GitHub 호스트키, ngrok 에이전트 설정과 고정 도메인(`ingress.env`)이 있다. `runtime/`에는 JRE, Neo4j, Python 환경, Cloudflare·ngrok 에이전트 및 digest를 대조한 Ollama 모델이 있다. 디스크의 Qwen 27B 레이어는 약 17.7 GB다. 공개 서비스는 연구실 전원·통신 및 터널 제공사의 계정 한도에 의존한다. [ngrok 무료 플랜 안내](https://ngrok.com/docs/pricing-limits/free-plan-limits)
