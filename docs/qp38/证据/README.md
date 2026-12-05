# QP-038 验收证据说明

本目录只提交能够公开复核的审计结论、聚合计数、命令、测试日志、脱敏后机器结果，以及与原始证据的 SHA-256 绑定。

## 原始证据分流

本轮工作树已把以下原始内容移出公开目录：

- 包含即时行情、逐笔成交、净值曲线或完整页面正文的 JSON；
- 显示实时指数、个股、K 线或第三方内容的截图；
- 无法证明允许再分发的上游响应。

原始文件完整保存在仓库外，入口为 `<QP_PRIVATE_EVIDENCE>/20261205/证据-完整原始/`。`PRIVATE_EVIDENCE_MANIFEST.json` 记录 269 个未公开文件的仓库相对路径、字节数与 SHA-256。该清单不包含私密内容，只用于证明仓库内摘要与原始证据之间的绑定关系。

## 仍未解决的公开历史风险

基线提交 `a119ab9` 的公开 Git 历史仍包含三张 QP-037 实时页面截图。删除当前工作树文件不会删除历史；在仓库转为私有、清理历史或取得明确再分发授权之前，不能声称这些截图未随公开仓库发布。QP-037 保持阻塞，相关证据不得继续发布。未经用户明确授权，本次不重写 Git 历史。

## 公开文档的边界

- 聚合规模、测试通过数和结论可以公开；个人自选代码、分组名、账户、订单、邮箱和凭据不公开。
- 数据来源是否允许再分发，与“文件哈希是否一致”是两件事。哈希只能证明内容未被改写，不能授予行情授权。
- 因此 QP-034 仍按真实授权与成交量质量结果保持失败，不能因为证据已脱敏或归档而通过。
- QP-011、QP-017、QP-021、QP-022、QP-013、QP-016、QP-027 的原始截图或原始响应移出当前工作树后，相关结论仍以同代码测试、聚合摘要和原始文件哈希为证据；相关台账状态不会因文件分流而提高。
- QP-037 不适用上述说明：它的三张原始截图仍存在于公开 Git 历史，隐私风险尚未解决，因此不得发布，也不得标记通过。

## 校验

```bash
python3 - <<'PY'
import hashlib, json
from pathlib import Path

root = Path(".")
manifest = json.loads((root / "PRIVATE_EVIDENCE_MANIFEST.json").read_text())
for item in manifest["entries"]:
    private = Path("<QP_PRIVATE_EVIDENCE>/20261205/证据-完整原始") / Path(
        item["repository_path"]
    ).relative_to("docs/qp38/证据")
    assert private.is_file(), private
    assert private.stat().st_size == item["size_bytes"]
    assert hashlib.sha256(private.read_bytes()).hexdigest() == item["sha256"]
print(f"verified {len(manifest['entries'])} private evidence files")
PY
```
