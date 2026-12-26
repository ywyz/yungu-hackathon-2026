# 幼见明天 · 路演版

[云谷公开体验](https://ecfb32ce.app.yungu.org/)　·　[GitHub Pages 备用](https://ywyz.github.io/yungu-hackathon-2026/)　·　[离线演示](dist/index.html)　·　[投影二维码](扫码体验.html)　·　[90 秒演示顺序](90秒路演.md)

这份独立的浏览器演示只使用四名虚构幼儿的样例。按顺序点击首页的绿色按钮，依次确认考勤、处理白天续假和独立核定晚托。可在病缺追踪模拟登记联系，表格中心提供 06 至 11 号表及浏览器打印。刷新保留进度，右上角「重新演示」回到初始状态。不同参观者的操作互不影响。

路演页面展示演示后端预先生成的情景结果，不保存真实班级数据，没有开放多人协同、任意考勤编辑或出账功能。云谷站使用平台访问统计。GitHub Pages 和离线文件无额外依赖。路演版与完整项目、kindergarten-manager-next 各自独立。

## 复制到路演电脑

解压路演包，双击「幼见明天-离线演示.html」，用 Chrome 或 Edge 打开。演示前确认「待确认 2 人」和 160 元，提前打开网页备用。观众使用手机扫码需连接网络，离线文件不依赖网络。

## 重建

在本目录执行 `node build.cjs` 打包出 `dist/index.html`。可直接复用 snapshots.js。需要从头生成快照时，使用本项目后端的 Python 虚拟环境运行 `fixtures.py`，它从初审后修复的 `33eb600` 取出虚构样例与后端，使用独立临时库。不会修改现有工作区的后端或数据。

GitHub Pages 仅发布 gh-pages 分支的 index.html 和 .nojekyll。云谷平台使用独立的 youjian-mingtian-roadshow 项目，发布时保留其平台配置和访问统计。不要直接把整个黑客松仓库或本机数据库打包发布。
