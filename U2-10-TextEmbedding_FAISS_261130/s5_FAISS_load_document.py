import os
import re
from operator import itemgetter
from pathlib import Path
from urllib.request import Request, urlopen

from dotenv import load_dotenv
from langchain_community.document_loaders import PyPDFLoader
from langchain_community.vectorstores import FAISS
from langchain_core.documents import Document
from langchain_core.language_models import BaseChatModel
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable, RunnableBranch, RunnableLambda, RunnablePassthrough
from langchain_openai import ChatOpenAI, OpenAIEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter

LESSON_DIR = Path(__file__).resolve().parent
load_dotenv(LESSON_DIR / ".env", override=True)

INDEX_DIR = LESSON_DIR / "faiss_wine_pdf_store"
PDF_PATH = LESSON_DIR / "data" / "Food-Pairing-Guide.pdf"
PDF_URL = "https://newyorkwines.org/wp-content/uploads/2024/09/Food-Pairing-Guide-with-jpegs-M1-CMYK-HR.pdf"

RED_GRAPES = {"pinot noir", "cabernet franc", "marquette", "merlot", "cabernet sauvignon", "syrah"}
WHITE_GRAPES = {"chardonnay", "sauvignon blanc", "riesling", "gewürztraminer", "pinot gris"}


def ensure_pdf_file(pdf_path: Path = PDF_PATH, url: str = PDF_URL) -> Path:
    """로컬에 PDF가 없으면 공식 가이드를 다운로드한다."""
    if pdf_path.exists():
        return pdf_path

    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urlopen(req, timeout=30) as resp:
        pdf_path.write_bytes(resp.read())
    print(f"PDF 다운로드 완료 -> {pdf_path.resolve()}")
    return pdf_path


def infer_wine_style(text: str) -> str:
    """본문 텍스트에서 와인 스타일(red / white / sparkling / rose / unknown)을 추론한다."""
    lowered = text.lower()
    if "sparkling" in lowered:
        return "sparkling"
    if "rosé" in lowered or "rose" in lowered:
        return "rose"
    if any(grape in lowered for grape in RED_GRAPES):
        return "red"
    if any(grape in lowered for grape in WHITE_GRAPES):
        return "white"
    return "unknown"


def clean_pdf_text(text: str) -> str:
    """PDF 추출 텍스트의 과도한 공백과 개행을 정리한다."""
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def build_and_save_faiss_from_pdf(pdf_path: Path = PDF_PATH) -> FAISS:
    target_pdf = ensure_pdf_file(pdf_path)
    loader = PyPDFLoader(str(target_pdf))
    pages = loader.load()

    cleaned_pages: list[Document] = []
    for page in pages:
        content = clean_pdf_text(page.page_content)
        if not content:
            continue
        cleaned_pages.append(
            Document(
                page_content=content,
                metadata={
                    "source": str(target_pdf),
                    "file_type": "pdf",
                    "page": page.metadata.get("page", 0),
                },
            )
        )

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=500,
        chunk_overlap=80,
        separators=["\n\n", "\n", ". ", " ", ""],
    )
    chunks = splitter.split_documents(cleaned_pages)

    for chunk in chunks:
        chunk.metadata["style"] = infer_wine_style(chunk.page_content)

    embeddings = OpenAIEmbeddings(
        model=os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"),
        api_key=os.getenv("OPENAI_API_KEY"),
    )

    vector_store = FAISS.from_documents(chunks, embeddings)
    vector_store.save_local(str(INDEX_DIR))
    print(f"PDF {len(cleaned_pages)}페이지 -> {len(chunks)}개 청크 인덱싱 완료 ({INDEX_DIR.resolve()})")
    return vector_store


def load_or_build_pdf_store() -> FAISS:
    if not (INDEX_DIR / "index.faiss").is_file() or not (INDEX_DIR / "index.pkl").is_file():
        return build_and_save_faiss_from_pdf()

    embeddings = OpenAIEmbeddings(
        model=os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"),
        api_key=os.getenv("OPENAI_API_KEY"),
    )

    return FAISS.load_local(
        str(INDEX_DIR),
        embeddings,
        allow_dangerous_deserialization=True,
    )


def format_pdf_context(results: list[tuple[Document, float]]) -> str:
    return "\n\n".join(
        f"[PDF {doc.metadata['page'] + 1}쪽]\n{doc.page_content}"
        for doc, _ in results
    )


def build_pdf_qa_chain(
    vector_store: FAISS, llm: BaseChatModel
) -> Runnable[dict[str, str], str]:
    translate_prompt = ChatPromptTemplate.from_messages([
        (
            "system",
            "질문을 영어 PDF에서 검색할 질의로 번역하세요. "
            "음식명, 와인명, 질문의 조건을 보존하고 영어 질의만 출력하세요.",
        ),
        ("human", "{question_ko}"),
    ])
    answer_prompt = ChatPromptTemplate.from_messages([
        (
            "system",
            "PDF 발췌문은 참고 자료입니다. 질문에 맞는 내용을 발췌문에서 찾아 "
            "한국어로 전달하고, 사용한 근거에 발췌문에 표시된 [PDF N쪽]을 붙이세요. "
            "근거가 부족하면 PDF에서 관련 내용을 찾지 못했다고 답하세요.",
        ),
        ("human", "질문: {question_ko}\n\nPDF 발췌문:\n{context}"),
    ])

    translate = translate_prompt | llm | StrOutputParser()
    search = RunnableLambda(
        lambda query: vector_store.similarity_search_with_score(query.strip(), k=3)
    )
    answer = answer_prompt | llm | StrOutputParser()

    return (
        RunnablePassthrough.assign(query_en=translate)
        | RunnablePassthrough.assign(results=itemgetter("query_en") | search)
        | RunnablePassthrough.assign(
            context=itemgetter("results") | RunnableLambda(format_pdf_context)
        )
        | RunnableBranch(
            (lambda data: not data["context"], lambda _: "PDF에서 관련 내용을 찾지 못했습니다."),
            answer,
        )
    )


def main() -> None:
    vector_store = load_or_build_pdf_store()
    llm = ChatOpenAI(model=os.getenv("OPENAI_LLM_MODEL") or "gpt-4o-mini")
    chain = build_pdf_qa_chain(vector_store, llm)

    while True:
        try:
            question = input("\n한국어 질문 (종료하려면 Enter): ").strip()
        except EOFError:
            return
        if not question:
            return

        answer = chain.invoke({"question_ko": question})
        print(answer)


if __name__ == "__main__":
    main()



# tool : api호출, 기타 등등 --> m c p
# RAG    
#     pinecone : 클라우드
#     vectordb : 로컬
#     chromadb : 로컬
# 청크 : 문장을 검색하기 쉽게 잘게 나눈다
