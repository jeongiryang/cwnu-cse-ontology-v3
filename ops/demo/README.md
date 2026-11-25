# 공개 시연 운영

[공개 챗봇](https://cwnu-cse-demo.vercel.app/)은 연구실 DSW에서 실행된다. 고정 Vercel 주소가 ngrok 원본으로 요청과 스트리밍 응답을 전달한다. Vercel에는 게이트웨이 경로 설정만 배포한다. [Vercel 외부 원본 라우팅](https://vercel.com/docs/routing/rewrites) 웹·Neo4j·모델은 루프백에 바인딩한다. ngrok은 웹 포트만 공개하고 요청 본문 캡처를 끈다. 업로드한 엑셀 파일은 저장하지 않는다. 판정 결과는 서버 계정의 tmpfs에서 최대 128건을 보관하며 30분 동안 유효하다. 웹 배포·재시작을 지나서도 같은 탭에서 이어 물을 수 있고, 서버 재부팅 시 메모리 저장소가 초기화된다.

현재 배포는 연구실의 1인 전수검사 결과에 연결한다. 기존 6,207건과 별도 독립 400건의 결과, 원문 대조 기록, 첫 글자·완료 시간을 확인해 실제 측정한 커밋을 선택한다. 중앙값 또는 95백분위가 기존보다 20% 이상 늘고 증가량이 첫 글자 0.25초 또는 완료 0.5초 이상이면 원인을 검토하고 다시 측정한다. `main`을 주기적으로 배포하던 타이머는 중지 상태를 유지한다.

완료 기록이 도착하면 읽기 전용 배포 키로 해당 커밋을 가져온다. 원문 그래프·모델·PDF·가상 성적표·졸업학점 스트리밍을 임시 포트에서 확인한 뒤 같은 서비스 소켓에서 웹을 교체한다. 전환 직후 내부 검사가 실패하면 기존 버전으로 되돌린다. 공개 주소에서도 학생 화면, 성적표 2건의 서로 다른 판정과 실제 한국어 스트리밍을 확인한다. 질문·답변·조회 기록과 배포 증빙은 서버의 `private/university-2026/public-rollout/published/`에 보관한다.

앱과 HTTPS 터널은 종료 시 자동 재시작한다. 10분마다 내부·공개 주소, Neo4j 편람과 모델 식별자를 확인한다. 연속 두 번 실패하면 해당 연구실 서비스를 재시작하고, 반복 복구 사이에는 최소 30분의 간격을 둔다. 게이트웨이 단독 장애는 별도 기록한다. 서버 부팅 때는 systemd linger로 웹·그래프·모델·터널이 로그인 없이 기동한다.

공개 버전의 답변 서버를 기동하면 27B가 GPU에 올라 있는지 확인한다. 메모리가 비어 있으면 편람 챗봇과 동일한 실행 설정으로 모델을 미리 읽는다. 상태 검사에서도 메모리에서 빠진 모델을 다시 올린다. [Ollama 모델 사전 로딩](https://docs.ollama.com/faq#how-can-i-preload-a-model-into-ollama-to-get-faster-response-times)

```sh
systemctl --user status cwnu-demo-qualified-publish.path cwnu-demo-web cwnu-demo-handbook-graph cwnu-demo-ingress
systemctl --user list-timers 'cwnu-demo-*'
journalctl --user -u cwnu-demo-qualified-publish -u cwnu-demo-health -n 30
```

서버 전용 디렉터리는 `~/projects/cwnu-cse-ontology-v3/demo`이다. `private/`에는 전용 DB 인증, 읽기 전용 배포 키, 확인한 GitHub 호스트키, ngrok 에이전트 설정과 고정 도메인(`ingress.env`)이 있다. `runtime/`에는 JRE, Neo4j, Python 환경, ngrok 에이전트 및 digest를 대조한 Ollama 모델이 있다. 디스크의 Qwen 27B 레이어는 약 17.7 GB다. 공개 서비스는 연구실 전원·통신 및 터널 제공사의 계정 한도에 의존한다. [ngrok 무료 플랜 안내](https://ngrok.com/docs/pricing-limits/free-plan-limits)
