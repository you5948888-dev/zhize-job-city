# -*- coding: utf-8 -*-
"""
稀疏检索模块
基于 BM25 算法实现稀疏向量检索，与稠密向量检索配合实现混合检索。

BM25 (Best Matching 25) 是经典的稀疏检索算法：
  - 基于词频 (TF) 和逆文档频率 (IDF)
  - 擅长精确匹配（如专有名词、技术栈名称）
  - 与稠密向量检索形成互补

依赖：
  - jieba: pip install jieba （中文分词；缺失时降级为字符级切分）

注意：BM25 评分由本模块 `BM25Retriever` **自行实现**（IDF / 词频饱和 / 长度归一化），
不依赖任何第三方 BM25 库。此处曾声称依赖 `rank_bm25`，而全文并无对应 import ——
照着装也用不上，还会让人误以为索引逻辑来自外部库，排查方向直接跑偏。
"""
import math
import os
import pickle
import uuid
from pathlib import Path
from typing import List, Dict, Tuple, Optional
from collections import Counter

from core.config import settings
from core.logger import get_logger

logger = get_logger("rag.sparse_retriever")

# 延迟加载依赖
_bm25 = None
_tokenizer = None
_doc_ids = None  # 文档 ID 列表，与 BM25 索引对应
_index_loaded = False

# 索引文件路径
_INDEX_DIR = Path(settings.CHROMA_PERSIST_DIR).parent / "sparse_index"
_INDEX_FILE = _INDEX_DIR / "bm25_index.pkl"
_DOCS_FILE = _INDEX_DIR / "bm25_docs.pkl"


def _get_tokenizer():
    """延迟加载中文分词器"""
    global _tokenizer
    if _tokenizer is not None:
        return _tokenizer
    
    try:
        import jieba
        # 禁用 jieba 的调试日志
        jieba.setLogLevel(20)
        _tokenizer = jieba
        logger.info("使用 jieba 分词器")
    except ImportError:
        logger.warning("jieba 未安装，使用简单的字符级分词")
        _tokenizer = None
    
    return _tokenizer


def tokenize_text(text: str) -> List[str]:
    """
    中文文本分词
    
    Args:
        text: 输入文本
    
    Returns:
        分词结果列表
    """
    if not text:
        return []
    
    # 清理文本
    text = text.lower().strip()
    
    tokenizer = _get_tokenizer()
    
    if tokenizer is not None:
        # 使用 jieba 分词
        tokens = list(tokenizer.cut(text))
        # 过滤停用词和短词
        tokens = [t.strip() for t in tokens if len(t.strip()) > 1]
    else:
        # 降级：简单的字符级分词（2-gram）
        tokens = []
        for i in range(len(text) - 1):
            tokens.append(text[i:i+2])
    
    return tokens


class BM25Retriever:
    """
    BM25 稀疏检索器
    
    实现标准 BM25 算法：
      - score(D, Q) = Σ IDF(qi) * (f(qi, D) * (k1 + 1)) / (f(qi, D) + k1 * (1 - b + b * |D| / avgdl))
    
    参数：
      - k1: 词频饱和参数（通常 1.2-2.0）
      - b: 文档长度归一化参数（通常 0.75）
    """

    def __init__(self, k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.corpus_tokens: List[List[str]] = []
        self.doc_ids: List[str] = []
        self.doc_freqs: Dict[str, int] = {}  # 包含该词的文档数
        self.doc_lens: List[int] = []  # 每个文档的长度
        self.avg_doc_len: float = 0.0
        self.num_docs: int = 0
        self._idf_cache: Dict[str, float] = {}

    def build_index(self, documents: List[Tuple[str, str]]):
        """
        构建 BM25 索引
        
        Args:
            documents: [(doc_id, text), ...] 文档列表
        """
        logger.info(f"开始构建 BM25 索引，文档数: {len(documents)}")
        
        self.corpus_tokens = []
        self.doc_ids = []
        self.doc_freqs = {}
        self.doc_lens = []
        
        for doc_id, text in documents:
            tokens = tokenize_text(text)
            self.corpus_tokens.append(tokens)
            self.doc_ids.append(doc_id)
            self.doc_lens.append(len(tokens))
            
            # 统计文档频率
            unique_tokens = set(tokens)
            for token in unique_tokens:
                self.doc_freqs[token] = self.doc_freqs.get(token, 0) + 1
        
        self.num_docs = len(self.corpus_tokens)
        self.avg_doc_len = sum(self.doc_lens) / self.num_docs if self.num_docs > 0 else 0
        
        # 预计算 IDF
        self._idf_cache = {}
        for term, freq in self.doc_freqs.items():
            self._idf_cache[term] = self._compute_idf(freq)
        
        logger.info(f"BM25 索引构建完成: {self.num_docs} 文档, {len(self.doc_freqs)} 词汇")

    def _compute_idf(self, doc_freq: int) -> float:
        """计算 IDF 值"""
        # 使用标准 BM25 IDF 公式
        return math.log((self.num_docs - doc_freq + 0.5) / (doc_freq + 0.5) + 1)

    def _compute_doc_score(self, query_tokens: List[str], doc_idx: int) -> float:
        """计算单个文档的 BM25 分数"""
        doc_tokens = self.corpus_tokens[doc_idx]
        doc_len = self.doc_lens[doc_idx]
        
        # 统计词频
        term_freqs = Counter(doc_tokens)
        
        score = 0.0
        for qt in query_tokens:
            if qt not in self._idf_cache:
                continue
            
            idf = self._idf_cache[qt]
            tf = term_freqs.get(qt, 0)
            
            # BM25 公式
            numerator = tf * (self.k1 + 1)
            denominator = tf + self.k1 * (1 - self.b + self.b * doc_len / self.avg_doc_len)
            score += idf * (numerator / denominator)
        
        return score

    def search(self, query: str, top_k: int = 20) -> List[Tuple[str, float]]:
        """
        BM25 检索
        
        Args:
            query: 查询文本
            top_k: 返回数量
        
        Returns:
            [(doc_id, score), ...] 按分数降序排列
        """
        if top_k <= 0:
            return []
        if not self.corpus_tokens:
            return []
        
        query_tokens = tokenize_text(query)
        if not query_tokens:
            return []
        
        # 计算所有文档的分数
        scores = []
        for i in range(self.num_docs):
            score = self._compute_doc_score(query_tokens, i)
            scores.append((self.doc_ids[i], score))
        
        # 按分数降序排序
        scores.sort(key=lambda x: x[1], reverse=True)
        
        return scores[:top_k]

    def save_index(self, path: Optional[Path] = None):
        """保存索引到文件（先写临时文件再原子替换，写入失败不能毁掉已有索引）。"""
        save_path = path or _INDEX_FILE
        save_path.parent.mkdir(parents=True, exist_ok=True)

        data = {
            "corpus_tokens": self.corpus_tokens,
            "doc_ids": self.doc_ids,
            "doc_freqs": self.doc_freqs,
            "doc_lens": self.doc_lens,
            "avg_doc_len": self.avg_doc_len,
            "num_docs": self.num_docs,
            "idf_cache": self._idf_cache,
            "k1": self.k1,
            "b": self.b,
        }

        tmp_path = save_path.with_name(f".{save_path.name}.{uuid.uuid4().hex}.tmp")
        try:
            with open(tmp_path, "wb") as f:
                pickle.dump(data, f)
                f.flush()
                os.fsync(f.fileno())
            # 直接 open(save_path,"wb") 会先截断旧文件：中途磁盘满/进程被杀后
            # 稀疏索引变成半截 pickle，下次启动加载失败，BM25 召回静默退化成 0 条
            os.replace(tmp_path, save_path)
        except Exception:
            try:
                if tmp_path.exists():
                    tmp_path.unlink()
            except OSError:
                logger.warning("清理 BM25 临时索引文件失败，磁盘可能残留 .tmp", exc_info=True)
            logger.warning("保存 BM25 索引失败，保留原有索引文件", exc_info=True)
            raise

        logger.info(f"BM25 索引已保存: {save_path}")

    def load_index(self, path: Optional[Path] = None) -> bool:
        """从文件加载索引"""
        load_path = path or _INDEX_FILE
        
        if not load_path.exists():
            logger.warning(f"BM25 索引文件不存在: {load_path}")
            return False
        
        try:
            with open(load_path, "rb") as f:
                data = pickle.load(f)
            
            self.corpus_tokens = data["corpus_tokens"]
            self.doc_ids = data["doc_ids"]
            self.doc_freqs = data["doc_freqs"]
            self.doc_lens = data["doc_lens"]
            self.avg_doc_len = data["avg_doc_len"]
            self.num_docs = data["num_docs"]
            self._idf_cache = data["idf_cache"]
            self.k1 = data.get("k1", 1.5)
            self.b = data.get("b", 0.75)
            
            logger.info(f"BM25 索引已加载: {self.num_docs} 文档")
            return True
        except Exception as e:
            logger.error(f"加载 BM25 索引失败: {e}")
            return False


# 全局单例
_retriever: Optional[BM25Retriever] = None


def get_bm25_retriever() -> BM25Retriever:
    """获取 BM25 检索器单例"""
    global _retriever
    if _retriever is None:
        _retriever = BM25Retriever()
    return _retriever


def build_bm25_index_from_db(db_session) -> int:
    """
    从数据库构建 BM25 索引
    
    Args:
        db_session: 数据库会话
    
    Returns:
        索引文档数量
    """
    from models.job import Job
    from services.rag.rag_service import build_weighted_document

    # 查询所有岗位
    jobs = db_session.query(Job).all()
    if not jobs:
        logger.warning("数据库中无岗位数据，跳过 BM25 索引构建")
        return 0

    # 构建文档列表
    documents = []
    for job in jobs:
        doc_text = build_weighted_document(job)
        if doc_text:
            documents.append((str(job.id), doc_text))

    # 在**独立实例**上构建，完成后再原子替换全局单例。
    # 不能直接改 get_bm25_retriever()：采集线程重建时主线程可能正在检索，
    # build_index 内部是多个属性的分步赋值，读线程会看到「词表已换、词频未换」
    # 的中间状态，检索结果直接错乱。替换引用是一次赋值，天然原子。
    global _retriever
    fresh = BM25Retriever()
    fresh.build_index(documents)
    fresh.save_index()
    _retriever = fresh

    return len(documents)


def search_bm25(query: str, top_k: int = 20) -> List[Tuple[str, float]]:
    """
    BM25 检索接口
    
    Args:
        query: 查询文本
        top_k: 返回数量
    
    Returns:
        [(doc_id, score), ...]
    """
    retriever = get_bm25_retriever()
    
    # 尝试加载索引
    if retriever.num_docs == 0:
        retriever.load_index()
    
    if retriever.num_docs == 0:
        logger.warning("BM25 索引为空，请先构建索引")
        return []
    
    return retriever.search(query, top_k)


__all__ = [
    "BM25Retriever",
    "get_bm25_retriever",
    "build_bm25_index_from_db",
    "search_bm25",
    "tokenize_text",
]
