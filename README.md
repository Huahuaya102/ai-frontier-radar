# AI 前沿雷达 · GitHub Pages

GitHub Actions 从官方 RSS、GitHub Releases、Hugging Face 模型仓库和 arXiv 采集数据，发布到 GitHub Pages。包括首页、搜索、来源状态及模型发布、视频生成、推理部署、4DGS 四个专题。

## 首次部署

1. 将本目录中的文件推送到 GitHub 仓库的默认分支，保留 `.github/workflows/radar-pages.yml` 的完整路径。
2. 在仓库 **Settings → Pages → Build and deployment → Source** 选择 **GitHub Actions**。
3. 打开 **Actions → AI 前沿雷达 → Run workflow**，选择默认分支。运行成功后，在 **Settings → Pages** 查看站点网址。

GitHub Free 可从公开仓库发布 Pages，网站内容也公开。使用其他套餐或组织仓库时，请确认 Pages 可用及组织允许工作流推送 `radar-data` 分支。

## 更新与代理

- 默认北京时间每日 **09:17** 调度，GitHub 高负载时可能延迟。也可随时手动运行。修改时间需同时改工作流的 UTC cron 和 `build_pages.py` 中的页面显示时间。
- 默认由 GitHub 托管运行器直连各来源。本机 Clash Verge 的 `127.0.0.1:7897` 只能由本机使用。
- 若个别来源确实需要代理，可在 **Settings → Secrets and variables → Actions** 新增 `RADAR_PROXY`，填写 GitHub 托管运行器可访问的 HTTP 代理。该值不会写入网页。保持为空即可直连。
- 单个来源出错时，其他来源继续更新，已入库内容保留。查看站点「采集来源」或 Actions 的采集日志定位问题。
- `radar-data` 分支由工作流保存 SQLite 数据。页面发布最近 180 天、最多 5000 条，搜索在浏览器完成。修改订阅请编辑默认分支中的 `sources.json`。
- 公开仓库长期没有活动时，GitHub 可能自动停用定时工作流，可在 Actions 重新启用。

## 本地预览

```text
python build_pages.py --offline
python -m http.server 8765 --directory dist
```

打开 http://localhost:8765 。移除 `--offline` 可在本地执行实际采集。
