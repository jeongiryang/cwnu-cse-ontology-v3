# 공개 시연 운영

[공개 챗봇](https://cwnu-cse-demo.vercel.app/)은 연구실 DSW에서 실행된다. 고정 Vercel 주소가 ngrok 원본으로 요청과 스트리밍 응답을 전달한다. Vercel에는 게이트웨이 경로 설정만 배포한다. [Vercel 외부 원본 라우팅](https://vercel.com/docs/routing/rewrites) 웹·Neo4j·모델은 루프백에 바인딩한다. ngrok은 웹 포트만 공개하고 요청 본문 캡처를 끈다. 업로드한 엑셀 파일은 저장하지 않는다. 판정 결과는 서버 계정의 tmpfs에서 최대 128건을 보관하며 30분 동안 유효하다. 웹 배포·재시작을 지나서도 같은 탭에서 이어 물을 수 있고, 서버 재부팅 시 메모리 저장소가 초기화된다.

비공개 저장소의 `main`을 1분마다 읽기 전용 배포 키로 확인한다. 새 커밋마다 독립 체크아웃을 준비하고, 의존성 지문에 해당하는 Python 환경을 사용한다. 원문 그래프·모델 식별자·PDF·가상 성적표·졸업학점 스트리밍을 검사한다. 후보가 통과하면 같은 서비스 소켓에서 웹을 교체하고 다시 검사한다. 전환 뒤 검사가 실패하면 이전 체크아웃으로 되돌린다. 다른 스냅숏을 기존 그래프에 덮어쓰는 변경은 차단되므로 원문 교체 시 별도 DB로 미리 이관한다.

앱과 HTTPS 터널은 종료 시 자동 재시작한다. 10분마다 로컬 및 공개 주소가 현재 빌드를 반환하는지 검사한다. 연속 두 번 실패하면 웹 또는 원본 터널을 재시작하고 반복 재시작 간격은 최소 30분으로 둔다. 고정 주소만 응답하지 않으면 이를 별도로 기록한다. 연구실 계정의 systemd linger가 활성화되어 로그인 세션이나 시연 PC 없이 기동한다. 두 모델은 기존 연구실 프로세스를 사용하고, 해당 포트가 비면 서버 디스크에 보관한 동일 모델을 기동한다.

```sh
systemctl --user status cwnu-demo-web cwnu-demo-graph cwnu-demo-ingress
systemctl --user list-timers 'cwnu-demo-*'
journalctl --user -u cwnu-demo-deploy -u cwnu-demo-health -n 30
systemctl --user start cwnu-demo-deploy
```

서버 전용 디렉터리는 `~/projects/cwnu-cse-ontology-v3/demo`이다. `private/`에는 전용 DB 인증, 읽기 전용 배포 키, 확인한 GitHub 호스트키, ngrok 에이전트 설정과 고정 도메인(`ingress.env`)이 있다. `runtime/`에는 JRE, Neo4j, Python 환경, ngrok 에이전트 및 digest를 대조한 Ollama 모델이 있다. 디스크의 Qwen 27B 레이어는 약 17.7 GB다. 공개 서비스는 연구실 전원·통신 및 터널 제공사의 계정 한도에 의존한다. [ngrok 무료 플랜 안내](https://ngrok.com/docs/pricing-limits/free-plan-limits)
