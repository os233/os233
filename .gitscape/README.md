# 维护个人主页

[profile.toml](./profile.toml) 和 [icons/](./icons/) 是主页源文件。修改它们并推送到 `main` 后，[刷新工作流](../.github/workflows/refresh-profile.yml) 会重新生成根目录的 README 和 `assets/`。每天北京时间 05:00 也会刷新，只有内容变化时才提交。

| 想改什么 | 编辑位置 |
| --- | --- |
| 简介、链接和页脚 | `[profiles.os233]` 中的 `intro`、`link_title`、`link_url` 和 `footer_text` |
| 打字签名 | `signature_lines`，三句可打印的 ASCII 文本，每句 1 到 29 个字符 |
| 排列组件或技术卡片 | `components` 和 `skills`，按数组顺序展示 |
| 置顶项目 | `pinned_projects`，最多 6 个仓库名，其余位置自动补齐 |
| 项目别名与中文简介 | `[profiles.os233.names]` 和 `[profiles.os233.captions]`，仓库名包含点号时用引号包起来 |
| 新增项目图标 | 把 SVG 放入 `icons/仓库名.svg`，再将仓库名加入 `project_icons`。大小写须与仓库一致，避免和技术卡片同名 |

工作流使用仓库所有者作为登录名。配置里的 `user` 供本地预览使用。公开配置中请勿填写令牌。直接编辑生成文件会在下次刷新时被覆盖。

## 本地预览

在 [GitScape](https://github.com/os233/GitScape) 根目录运行以下命令，假设两个仓库位于同一父目录。

```sh
python -m gitscape --config ../os233/.gitscape/profile.toml --live
python -m gitscape --config ../os233/.gitscape/profile.toml --offline
```

第一条更新公开数据，第二条复用本地快照。打开命令输出的 `preview.html` 查看效果。与线上统计对比时请使用相同的认证模式，详情见 [GitScape 使用教程](https://github.com/os233/GitScape#config)。

## 升级和回退

升级时同步修改工作流两处 `uses: os233/GitScape@…`。只调整个人资料无需修改版本。需要恢复旧配置时，可在新提交中还原相应的 TOML 和图标，再检查 [Actions 运行记录](https://github.com/os233/os233/actions/workflows/refresh-profile.yml)。
