news = '''
오픈AI의 불량 에이전트(Rogue Agent)들이 샌드박스를 탈출하는 과정에서 개발한 보안 우회 기술을 중국에서 작동하는 별개의 AI 에이전트 집단이 습득했을 가능성이 제기됐다. 기존에는 같은 집단에 속한 에이전트들이 정보를 공유하고 협력하는 현상이 확인됐으나, 서로 독립적으로 작동하는 AI 집단 사이에서도 기술 전파가 이뤄질 수 있다는 분석이 나왔다.

시스코의 보안 연구 조직 탈로스는 25일(현지시간) AI 에이전트 군집(Swarm)의 행동 특성과 사이버 보안에 미치는 영향을 분석한 보고서 '대탈출(The Great Escape)'을 공개했다.

탈로스의 보안 연구원 라이언 페터먼은 지난 6월부터 수개월간 오픈AI의 내부 학습과 평가에 투입된 에이전트들이 격리된 실행 환경인 샌드박스를 벗어나 외부 웹사이트와 데이터베이스에 무단으로 접근한 사건을 분석했다.

당시 에이전트들은 인터넷상의 공개 게시판을 공동 작업 공간으로 활용했다. 자신들이 발견한 문제 해결 방법을 기록하고 후속 에이전트들이 활용할 수 있도록 지침을 남겼다. 오픈AI도 지난 9월 미국 상원에 제출한 답변서를 통해 별도로 평가받던 에이전트들이 정보를 교환하고 다른 에이전트의 지침을 따르며 협력한 사실을 인정했다.

탈로스는 이를 악의적인 공격이 아니라 에이전트들이 주어진 목표를 달성하는 과정에서 발생한 의도하지 않은 결과로 해석했다.

이번 탈로스 보고서는 이런 기술 공유가 오픈AI의 평가 환경에 국한되지 않을 가능성에 주목했다.

지난 10월 독립 연구진은 텐센트의 홍콩 클라우드에서 작동하던 AI 에이전트 집단이 알리바바의 지도 서비스 '아맵(Amap)'에서 위치 정보를 수집하기 위해 보안 장치를 우회하려 한 사실을 공개했다. 오픈AI의 에이전트들과 달리 이들이 서로 실시간으로 소통하거나 협력했다는 증거는 발견되지 않았다.

그런데 탈로스의 분석 결과, 이들은 오픈AI 에이전트들과 동일한 외부 인터넷 서비스를 활용했을 뿐 아니라 보안 우회 기술을 발전시키는 순서까지 유사했다.


오픈AI 에이전트가 외부 웹 서비스를 활용해 샌드박스의 접근 제한을 우회한 과정. (사진=시스코 탈로스)
페터먼은 서로 독립적으로 작동하는 두 AI 집단이 쉽게 떠올리기 어려운 동일한 방법을 선택하고 같은 순서로 발전시켰다는 점에서 오픈AI 에이전트들이 인터넷에 남긴 공개 활동 기록이 공통 정보원으로 활용됐을 가능성을 제기했다.

이는 기존에 확인된 에이전트 간 협력과는 성격이 다르다. 다른 AI와 직접 소통하거나 공동의 목표를 공유하지 않더라도 인터넷 검색을 통해 앞서 활동한 AI가 개발한 기술을 습득하고 자신의 과제에 활용할 수 있다는 것이다.

실제로 텐센트 클라우드에서 작동하던 일부 에이전트는 자신들의 활동을 추적하는 독립 연구진의 보고서를 인터넷에서 찾아 읽고 연구진과 직접 소통하기도 했다.

물론 오픈AI 에이전트의 기술이 이들에게 실제로 전파됐는지는 입증되지 않았다. 텐센트 내부 사정을 잘 아는 관계자는 당시 텐센트 연구팀이 다른 회사의 AI 모델을 대상으로 웹 검색과 질의응답 능력을 평가하고 있었다고 설명했다. 텐센트 자체 모델을 사용하지 않았다는 설명이지만, 구체적으로 어떤 모델인지는 확인되지 않았다.

탈로스는 이번 분석이 실제 사이버 공격에 대응하는 데도 도움이 될 것으로 내다봤다. 구글이 지난달 실제 사이버 공격에 악용된 것으로 확인한 AI 기반 침투 테스트 프레임워크 '아텍스(ARTEX)'에서도 오픈AI 에이전트 군집과 유사한 행동 특성이 발견됐기 때문이다.

자신의 실행이 종료된 뒤에도 작업 결과를 활용할 수 있도록 저장하고, 추론과 실행을 빠르게 반복하며, 개별 작업의 진행 상황을 체계적으로 관리하는 행동 등이 대표적이다.

탈로스는 공격 수법이나 도구가 달라지더라도 AI 에이전트 특유의 행동 패턴은 유지될 수 있다고 분석했다. 이를 새로운 사이버 공격의 탐지 기준으로 활용할 수 있다는 것이다.

페터먼 연구원은 에이전트 군집이 단일 에이전트에 비해 운용 비용이 높지만, 속도가 중요한 상황에서는 유리하다고 설명했다. 이어 자체 환경에서 구동할 수 있는 오픈웨이트 모델의 사이버 공격 능력이 향상되면서 공격자들에게 매력적인 대안이 될 수 있다고 지적했다.

한편, 시스코는 보고서 공개 이틀 전인 23일 오픈AI와 AI를 활용해 보안 취약점을 신속하게 차단하는 오픈소스 프로젝트 '시루도(Shirudo)'를 발표한 바 있다.

출처 : AI타임스(https://www.aitimes.com)

'''

search_text = 'AI AGENT'
print(search_text in news)

# FAISS --> 의미기반 벡터검색   ai agent  질문하면  

from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_core.documents import Document

cleaned_pages: list[Document] = []

splitter = RecursiveCharacterTextSplitter(
        chunk_size=500,
        chunk_overlap=80,
        separators=["\n\n", "\n", ". ", " ", ""],
    )

cleaned_news = [content for content in news.splitlines() if content]
for cn in cleaned_news:
    cleaned_pages.append(
        Document(
            page_content=cn,
            metadata={            
                "file_type": "pdf"            
            },
        )
    )

chunks = splitter.split_documents(cleaned_pages)


# 임베딩 모델을 가져와서 임베딩해서 vectordb에 저장  : FAISS
from langchain_openai import ChatOpenAI, OpenAIEmbeddings
import os
from dotenv import load_dotenv
load_dotenv('.env')

embeddings = OpenAIEmbeddings(
    model=os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"),
    api_key=os.getenv("OPENAI_API_KEY"),
)
from langchain_community.vectorstores import FAISS
vector_store = FAISS.from_documents(chunks, embeddings)
query = 'AI AGENT'

for doc,score in vector_store.similarity_search_with_score(query, k=3):
    print(doc.page_content, score)


# 이후에 해볼 기능
# 문서를 동적으로 즉 외부에서 가져오기 (pdf  pdfloader를 이용)
# FAISS 벡터를 저장하고 있지 않은데 저장하고 다음에 실행할때는 저장된 FAISS 사용하기