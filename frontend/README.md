# ProjectKino Frontend

Vue 3 + TypeScript + Vite + Tailwind CSS v4 的黑金短剧创作前端工程，已完整接入正式后端（`backend`）的认证鉴权、项目持久化、剧本生成、资产库与批量生图、分镜与批量生视频、本集 FFmpeg 免费合成、积分账单与卡密兑换、系统公告、轮播图与风格配置以及管理后台。

## 目录概览

```text
src/
├── components/      # 统一 UI 原语（UiButton / UiInput / UiSelect / UiDataTable / UiDialog 等）与业务通用组件
├── composables/     # 跨模块通用组合式函数（如 useElapsedTicker）
├── domain/          # 跨模块共享领域常量与文案（labels.ts）
├── features/
│   ├── account/     # 个人中心（积分账单、卡密兑换、账号安全）
│   ├── admin/       # 管理后台（概览、用户、模型、任务、项目、公告、风格、轮播图、兑换码、系统设置）
│   ├── announcements/ # 系统公告弹窗与未读状态
│   ├── art-styles/  # 视觉风格字典与 WebP 压缩上传
│   ├── assets/      # 个人素材库
│   ├── banners/     # 工作台轮播图与动态入口图
│   ├── canvas/      # 自由画布编辑器
│   ├── dashboard/   # 工作台首页
│   ├── projects/    # 短剧项目列表
│   └── studio/      # 短剧创作工坊（剧本 / 资产 / 分镜 / 合成）
├── layouts/         # 工作台与后台共用外壳
├── lib/             # HTTP 客户端、格式化与错误提取、统一 OSS 直传工具
├── router/          # 路由定义与权限守卫
├── stores/          # 全局会话（auth）与 UI 通知（ui）状态
└── styles/          # 设计令牌与全局样式层
```

## 本地运行

```powershell
cd frontend
npm install
npm run dev
```

常用地址：

- 首页：`http://127.0.0.1:5173/`
- 登录／注册：`http://127.0.0.1:5173/login`
- 工作台：`http://127.0.0.1:5173/workspace`
- 管理后台（需管理员角色）：`http://127.0.0.1:5173/admin`
- 组件预览（仅开发环境）：`http://127.0.0.1:5173/__dev/components`

## 质量检查与构建

```powershell
npm run lint
npm run typecheck
npm test
npm run build
```

部署时需要将前端路由请求回退到 `index.html`，并将 `/api/v1` 代理至 FastAPI 后端。
