from langchain_text_splitters import RecursiveCharacterTextSplitter
content = [
    '''
동해.물 과 백.두.산 이
마르고 닳도록
'''
    ]
from langchain_core.documents import Document
documents = [Document(page_content=text, metadata={"source": "sample"}) for text in content]


splitter = RecursiveCharacterTextSplitter(
    chunk_size=5,
    chunk_overlap=2,
    separators=["\n\n", "\n", ".", " ", ""],
)
chunks = splitter.split_documents(documents)
print(chunks)
