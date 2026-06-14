# parsing — 解析服务

把 PDF 变成结构化内容：正文/公式/表/图 + 论文元数据 + 引用边。

## 流程
1. **版面解析**（`_parse_document` 分发器）：
   - **MinerU 云端精准 API**（`provider=mineru` / `auto` 检测）：
     获取签名上传 URL → PUT 上传 → 轮询任务结果 → 下载 Zip → 解析 `content_list.json` → Blocks
   - **Docling**（`provider=docling` / fallback）：本地开源解析
2. **图片上传**（`_upload_figures`）：通用化，MinerU 自带图片已上传，Docling 通过 PyMuPDF bbox 裁剪
3. **参考文献抽取**：GROBID（默认结构化）/ LLM（失败降级）
4. **图片描述**：VLM (clients/llm) 中文描述

写入：`papers`（元数据）、`citations`（引用边）、`doc_blocks`（表/图/公式父块）、MinIO `figures`（图片）。

## 关键约定（踩坑预防）
- **绝不丢页码/图**：每个 block 记录 `page_num/bbox`，图存 MinIO 并回填 `image_key`。
- **双栏**：信任 Docling/MinerU 的阅读序，不要自己按坐标硬拼。
- **大表**：整表 HTML 存 `doc_blocks`，不在这里切碎（切分在 indexing）。
- **幂等**：按 `file_hash` 去重，重复文件不重复解析。
- 解析是 CPU/GPU 重活，**只在 worker 里跑**，不在请求线程。

## Provider 配置
| 配置项 | 默认值 | 说明 |
|---|---|---|
| `DOCUMENT_PARSER_PROVIDER` | `auto` | `auto`/`mineru`/`docling` |
| `DOCUMENT_PARSER_FALLBACK_PROVIDER` | `docling` | `none`/`docling` |
| `MINERU_API_TOKEN` | 空 | MinerU 云端 API Token（必须配置） |
| `MINERU_MODEL_VERSION` | `vlm` | `pipeline`/`vlm`/`MinerU-HTML` |
| `DOCLING_ENABLE_OCR` | `false` | 是否启用 OCR |

## 接口（被 worker 调用）
- `parse_paper(user_id, paper_id, pdf_key) -> ParseResult`：解析一篇，落库落 MinIO，返回 block 列表给 indexing。

## 当前状态
- MinerU 云端精准 API（vlm 模型）已集成，通过 `auto` 模式智能检测 + fallback 机制。
- GROBID 为默认元数据/参考文献解析 Provider。
