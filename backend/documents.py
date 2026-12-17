import io

from docx import Document
from pypdf import PdfReader


def read_document(filename, content):
    name = (filename or "").lower()
    if name.endswith((".txt", ".md")):
        return content.decode("utf-8", errors="ignore")
    if name.endswith(".docx"):
        document = Document(io.BytesIO(content))
        return "\n".join(paragraph.text for paragraph in document.paragraphs if paragraph.text.strip())
    if name.endswith(".pdf"):
        reader = PdfReader(io.BytesIO(content))
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    raise ValueError("请上传 TXT、Markdown、PDF 或 Word 文档")
