# uptime-monitor

30분마다 운영 중인 사이트를 점검하고, 문제가 있으면 실행이 실패해 GitHub가 계정 메일로 알려 줍니다.

| 대상 | 점검 |
|---|---|
| 렌트메이트 `rentmate-kr.duckdns.org` | 첫 화면 200, 구글·카카오 로그인 설정, robots.txt, TLS 인증서 남은 기간 14일 이상 |
| 증시흐름 `market-brief-4ns.pages.dev` | 첫 화면 200, `data/latest.json` 200, 최신 브리핑이 4일 이내 |

- 점검 코드: [`scripts/check.py`](scripts/check.py) (Python 표준 라이브러리만 사용)
- 실행 기록: Actions 탭. 각 실행의 Summary에 점검표가 나옵니다.
- 알림이 오지 않으면 GitHub → Settings → Notifications → Actions에서 "Send notifications for failed workflows only"와 Email이 켜져 있는지 확인하세요.
- GitHub 예약 실행은 몇 분에서 수십 분 늦게 시작될 수 있습니다. 즉시 알림이 필요하면 UptimeRobot 같은 외부 서비스를 함께 쓰세요.
- 공개 저장소의 예약 실행은 60일 동안 활동이 없으면 꺼지므로, 일주일에 한 번 `keepalive.txt`를 커밋합니다.
