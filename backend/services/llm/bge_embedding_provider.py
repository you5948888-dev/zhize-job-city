# -*- coding: utf-8 -*-
"""
BGE Embedding Provider - 智源研究院向量模型集成
支持模型：
  - BAAI/bge-m3：多语言向量模型，1024 维
  - BAAI/bge-base-zh-v1.5：中文向量模型，768 维

API 格式：OpenAI Embeddings 兼容
"""
import httpx
import json
from typing import List, Optional, Dict, Any
from core.config import settings
from core.logger import get_logger

logger = get_logger("llm.bge_embedding")


class BGEEmbeddingProvider:
    """
    BGE 向量模型 Provider
    
    特点：
      - 支持 OpenAI Embeddings API 格式
      - 支持稠密向量和稀疏向量
      - 支持批量处理
      - 1024 维向量（bge-m3）
    """

    def __init__(
        self,
        api_base_url: str,
        # 与服务端 /v1/models 一致：当前库是 1024 维的 BAAI/bgem3，
        # 写成 bge-m3 会在服务端找不到模型（404）
        model_name: str = "BAAI/bgem3",
        api_key: Optional[str] = None,
    ):
        self.api_base_url = api_base_url.rstrip("/")
        self.model_name = model_name
        self.api_key = api_key
        self._dimension = None

    @property
    def dimension(self) -> int:
        """向量维度"""
        if self._dimension is None:
            # bge-m3 默认 1024 维
            if "m3" in self.model_name.lower():
                self._dimension = 1024
            elif "base" in self.model_name.lower():
                self._dimension = 768
            else:
                self._dimension = 1024  # 默认
        return self._dimension

    def _build_headers(self) -> dict:
        """构建请求头"""
        headers = {
            "Content-Type": "application/json",
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def embed_texts(
        self,
        texts: List[str],
        batch_size: int = 32,
    ) -> List[List[float]]:
        """
        批量文本转向量
        
        Args:
            texts: 文本列表
            batch_size: 批量大小
        
        Returns:
            向量列表，每个向量是 float 列表
        """
        if not texts:
            return []
        
        all_embeddings = []
        headers = self._build_headers()
        
        # 分批处理
        for i in range(0, len(texts), batch_size):
            batch = texts[i:i + batch_size]
            
            payload = {
                "model": self.model_name,
                "input": batch,
            }
            
            try:
                with httpx.Client(timeout=60) as client:
                    response = client.post(
                        f"{self.api_base_url}/embeddings",
                        json=payload,
                        headers=headers,
                    )
                
                if response.status_code != 200:
                    error_body = response.text[:500]
                    logger.error(f"BGE Embedding 调用失败: HTTP {response.status_code}, {error_body}")
                    raise RuntimeError(f"Embedding 调用失败: {error_body}")
                
                data = response.json()
                embeddings = data.get("data", [])
                
                # 按 index 排序
                embeddings.sort(key=lambda x: x.get("index", 0))
                
                for emb in embeddings:
                    all_embeddings.append(emb["embedding"])
                    
            except httpx.TimeoutException:
                logger.error("BGE Embedding 调用超时")
                raise RuntimeError("Embedding 服务超时")
            except httpx.ConnectError:
                logger.error("无法连接 BGE Embedding 服务")
                raise RuntimeError("无法连接 Embedding 服务")
            except Exception as e:
                logger.error(f"BGE Embedding 调用异常: {e}")
                raise
        
        return all_embeddings

    def embed_text(self, text: str) -> List[float]:
        """
        单文本转向量
        
        Args:
            text: 输入文本
        
        Returns:
            向量（float 列表）
        """
        results = self.embed_texts([text])
        return results[0] if results else []

    def embed_texts_with_sparse(
        self,
        texts: List[str],
        batch_size: int = 32,
    ) -> Dict[str, Any]:
        """
        批量文本转向量（包含稀疏向量）
        
        BGE-M3 支持同时输出稠密向量和稀疏向量
        
        Args:
            texts: 文本列表
            batch_size: 批量大小
        
        Returns:
            {
                "dense": [[float, ...], ...],      # 稠密向量
                "sparse": [{index: value, ...}, ...]  # 稀疏向量
            }
        """
        if not texts:
            return {"dense": [], "sparse": []}
        
        all_dense = []
        all_sparse = []
        headers = self._build_headers()
        
        for i in range(0, len(texts), batch_size):
            batch = texts[i:i + batch_size]
            
            payload = {
                "model": self.model_name,
                "input": batch,
                "encoding_format": "float",
                # 请求稀疏向量（如果 API 支持）
                "extra_body": {"return_sparse": True},
            }
            
            try:
                with httpx.Client(timeout=60) as client:
                    response = client.post(
                        f"{self.api_base_url}/embeddings",
                        json=payload,
                        headers=headers,
                    )
                
                if response.status_code != 200:
                    error_body = response.text[:500]
                    logger.error(f"BGE Embedding 调用失败: {error_body}")
                    raise RuntimeError(f"Embedding 调用失败: {error_body}")
                
                data = response.json()
                embeddings = data.get("data", [])
                embeddings.sort(key=lambda x: x.get("index", 0))
                
                for emb in embeddings:
                    all_dense.append(emb.get("embedding", []))
                    # 稀疏向量可能在 extra 字段
                    sparse = emb.get("sparse_embedding", {})
                    all_sparse.append(sparse)
                    
            except Exception as e:
                logger.error(f"BGE Embedding 调用异常: {e}")
                raise
        
        return {"dense": all_dense, "sparse": all_sparse}

    def health_check(self) -> bool:
        """
        健康检查：测试 Embedding 服务是否可用
        
        Returns:
            True 表示服务正常
        """
        try:
            result = self.embed_text("测试文本")
            return len(result) > 0
        except Exception as e:
            logger.error(f"BGE 健康检查失败: {e}")
            return False


# 全局实例（延迟初始化）
_bge_provider: Optional[BGEEmbeddingProvider] = None


def get_bge_provider() -> BGEEmbeddingProvider:
    """
    获取 BGE Embedding Provider 单例
    
    配置项：
      - BGE_API_BASE_URL: API 基础地址
      - BGE_MODEL_NAME: 模型名称
      - BGE_API_KEY: API Key（可选）
    """
    global _bge_provider
    
    if _bge_provider is None:
        # 不再内置内网地址兜底：缺失配置时应显式报错。
        # 悄悄连某个写死的 IP，会在换机器/换网络后表现为"莫名超时"，极难排查。
        api_base_url = (getattr(settings, 'BGE_API_BASE_URL', '') or '').strip()
        if not api_base_url:
            raise RuntimeError(
                "BGE_API_BASE_URL 未配置：向量检索依赖 embedding 服务，请在 .env 中设置该项"
            )
        model_name = getattr(settings, 'BGE_MODEL_NAME', 'BAAI/bgem3')
        api_key = getattr(settings, 'BGE_API_KEY', '')
        
        _bge_provider = BGEEmbeddingProvider(
            api_base_url=api_base_url,
            model_name=model_name,
            api_key=api_key,
        )
        logger.info(f"BGE Embedding Provider 初始化: {model_name} @ {api_base_url}")
    
    return _bge_provider


def embed_text(text: str) -> List[float]:
    """便捷函数：单文本转向量"""
    return get_bge_provider().embed_text(text)


def embed_texts(texts: List[str], batch_size: int = 32) -> List[List[float]]:
    """便捷函数：批量文本转向量"""
    return get_bge_provider().embed_texts(texts, batch_size)


__all__ = [
    "BGEEmbeddingProvider",
    "get_bge_provider",
    "embed_text",
    "embed_texts",
]
