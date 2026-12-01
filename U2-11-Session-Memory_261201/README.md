# RunnableWithMessageHistory 전체 실행 흐름

## 1. 코드의 목적

사용자별·세션별 대화 이력을 PostgreSQL에 저장하고, 다음 질문이 들어오면 해당 이력을 조회하여 모델에 함께 전달한다.

- `user_id`: 사용자 식별자
- `session_id`: 사용자의 대화방 식별자
- `scoped_uuid`: 두 식별자를 조합하여 만든 DB용 세션 UUID

같은 `user_id`와 `session_id`를 사용하면 같은 대화 이력을 이어서 사용한다.

## 2. 전체 실행 흐름도

```mermaid
sequenceDiagram
    participant M as 실행 코드
    participant H as RunnableWithMessageHistory
    participant F as get_user_session_history
    participant D as PostgreSQL
    participant L as 프롬프트와 LLM

    Note over M,D: 실행 준비

    M->>M: load_dotenv로 환경변수 로드
    M->>D: psycopg.connect로 동기 연결 생성
    M->>D: init_database_tables 실행
    M->>M: build_conversational_chain으로 체인 생성
    M->>M: cfg에 user_id와 session_id 지정

    Note over M,D: 실습 시작 전 기존 메시지 초기화

    M->>F: 사용자 ID와 세션 ID 전달
    F->>F: 두 ID를 조합하여 UUID 생성
    F->>D: chat_sessions 생성 또는 updated_at 갱신
    D-->>F: COMMIT 완료
    F-->>M: PostgresChatMessageHistory 객체 반환
    M->>D: clear로 해당 UUID의 메시지 삭제

    Note over M,L: 같은 설정으로 두 번의 질문을 순서대로 실행

    loop 첫 번째 질문과 두 번째 질문
        M->>H: chain.invoke로 현재 질문과 cfg 전달
        H->>H: configurable에서 두 식별자 확인
        H->>F: user_id와 session_id를 인자로 전달
        F->>F: 동일한 규칙으로 세션 UUID 생성
        F->>D: chat_sessions 생성 또는 updated_at 갱신
        D-->>F: COMMIT 완료
        F-->>H: 해당 UUID의 이력 객체 반환

        H->>D: 해당 UUID의 이전 메시지 조회
        D-->>H: 저장 순서대로 메시지 목록 반환

        H->>L: 현재 질문과 history 전달
        L->>L: 시스템 지시 + 이전 대화 + 현재 질문 구성
        L->>L: 모델 API 호출
        L-->>H: AIMessage 반환

        H->>D: 현재 사용자 질문과 AI 답변 추가
        D-->>H: COMMIT 완료
        H-->>M: AIMessage 반환
        M->>M: 응답의 content 출력
    end
```

## 3. 설정값이 이력 함수로 전달되는 과정

### 실행할 때 전달하는 설정

```python
cfg = {
    "configurable": {
        "user_id": "student_kim",
        "session_id": "dinner_plan_01",
    }
}
```

### 이력 선택에 사용할 설정 항목 정의

```python
history_factory_config=[
    ConfigurableFieldSpec(
        id="user_id",
        annotation=str,
        name="User ID",
        description="사용자 고유 식별자",
        default="guest",
    ),
    ConfigurableFieldSpec(
        id="session_id",
        annotation=str,
        name="Session ID",
        description="대화 세션 식별자",
        default="default",
    ),
]
```

`RunnableWithMessageHistory`는 설정 항목의 `id`를 기준으로 값을 꺼내 다음 형태로 함수를 호출한다.

```python
get_user_session_history(
    user_id="student_kim",
    session_id="dinner_plan_01",
)
```

함수에서는 두 값을 조합하여 DB용 UUID를 만든다.

```python
scoped_uuid = str(
    uuid.uuid5(
        uuid.NAMESPACE_DNS,
        "student_kim:dinner_plan_01",
    )
)
```

같은 두 식별자를 사용하면 같은 UUID가 생성되므로 같은 대화 이력을 조회한다.

> 현재 코드의 직접적인 invoke 호출에서는 ConfigurableFieldSpec의 default가
> 생략된 설정값을 자동으로 채우지 않는다.
> user_id와 session_id를 cfg에 모두 명시한다.

## 4. 첫 번째 질문 처리

### 사용자 입력

```text
이번 주말 기념일 저녁으로 스테이크를 먹을 예정이고 예산은 8만원대야.
```

### 조회한 이전 대화

실행 직전에 `clear()`를 호출했으므로 이전 메시지는 없다.

```python
history = []
```

### 모델에 전달되는 메시지

| 순서 | 역할 | 내용 |
|---|---|---|
| 1 | system | 응답 방식과 기본 지침 |
| 2 | human | 태그로 감싼 첫 번째 질문 |

### 응답 후 DB에 저장되는 메시지

| 저장 순서 | 유형 | 내용 |
|---|---|---|
| 1 | human | 첫 번째 질문 원문 |
| 2 | ai | 첫 번째 AI 답변 |

첫 번째 호출과 저장이 정상 완료되면 메시지 수는 2개가 된다.

## 5. 두 번째 질문 처리

### 사용자 입력

```text
방금 내가 말한 메뉴랑 예산 기억나?
거기 맞춰서 와인 스타일 하나만 추천해줘.
```

### 조회한 이전 대화

같은 `cfg`를 사용하므로 첫 번째 질문과 답변을 조회한다.

```python
history = [
    HumanMessage(content="첫 번째 질문 원문"),
    AIMessage(content="첫 번째 AI 답변"),
]
```

### 모델에 전달되는 메시지

| 순서 | 역할 | 내용 |
|---|---|---|
| 1 | system | 응답 방식과 기본 지침 |
| 2 | human | 첫 번째 질문 원문 |
| 3 | ai | 첫 번째 AI 답변 |
| 4 | human | 태그로 감싼 두 번째 질문 |

모델은 이전 질문에 포함된 메뉴와 예산을 함께 읽고 두 번째 답변을 생성한다.

### 응답 후 DB에 저장되는 전체 메시지

| 저장 순서 | 유형 | 내용 |
|---|---|---|
| 1 | human | 첫 번째 질문 원문 |
| 2 | ai | 첫 번째 AI 답변 |
| 3 | human | 두 번째 질문 원문 |
| 4 | ai | 두 번째 AI 답변 |

두 번째 호출과 저장이 정상 완료되면 메시지 수는 4개가 된다.

기존 메시지를 다시 저장하는 것이 아니라, 이번 질문과 답변 2개를 추가한다.

## 6. 각 구성 요소의 역할

| 구성 요소 | 역할 |
|---|---|
| `ConfigurableFieldSpec` | 이력 선택에 필요한 설정 항목을 정의한다. |
| `cfg["configurable"]` | 이번 실행에 사용할 사용자 ID와 세션 ID를 전달한다. |
| `get_user_session_history()` | 세션 UUID를 만들고 해당 이력 객체를 반환한다. |
| `chat_sessions` | 사용자, 세션 제목, 갱신 시각 등의 메타데이터를 저장한다. |
| `chat_message_store` | 사용자 질문과 AI 답변을 저장한다. |
| `PostgresChatMessageHistory` | 해당 UUID의 메시지 조회·추가·삭제를 담당한다. |
| `input_messages_key="input"` | 현재 사용자 질문이 들어 있는 키를 지정한다. |
| `history_messages_key="history"` | 이전 메시지를 넣어 전달할 키를 지정한다. |
| `MessagesPlaceholder("history")` | 이전 메시지를 프롬프트에 삽입한다. |
| `prompt \| llm` | 프롬프트를 구성하고 모델을 호출한다. |
| `RunnableWithMessageHistory` | 실행 전 이력 조회와 실행 후 메시지 저장을 연결한다. |

## 7. 실행 결과를 이해할 때 주의할 점

- AI가 이전 내용을 활용하는 이유는 DB에서 읽은 대화를 다음 모델 요청에 다시 포함하기 때문이다.
- 시스템 프롬프트는 매번 모델에 전달하지만, 현재 이력 관리 구조에서 자동으로 DB에 저장하지는 않는다.
- 사용자 질문은 `input`의 원문으로 저장된다. 프롬프트가 덧붙인 `<untrusted_user_input>` 태그는 저장되지 않는다.
- `clear()`는 해당 UUID의 메시지를 삭제한다. 이 메서드 자체가 `chat_sessions`의 메타데이터를 삭제하지는 않는다.
- 현재 프로그램은 실행할 때마다 `clear()`를 호출한다. 재실행 후에도 대화를 이어가려면 이 줄을 제거한다.
- 사용자별 이력 분리와 접근 권한 검사는 별개이다. 실제 서비스에서는 인증된 사용자 정보로 `user_id`를 설정하고 세션 접근 권한을 검사한다.