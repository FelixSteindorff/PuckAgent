/**
 * The services Settings → Connectors offers: each one's remote MCP server and how
 * it lets a client in. Checked against the live endpoints on 2026-10-04 (a bare
 * `initialize` to each: a 401 with `resource_metadata` is the MCP authorization
 * flow, a 200 is an open server, a 401 without metadata wants a key). The
 * text is ours; the names and addresses are the vendors'. Shared by the host
 * (what to connect to) and the browser (what to show), so no React here.
 */

export type Category = 'work' | 'dev' | 'design' | 'money' | 'data' | 'infra' | 'search' | 'talk' | 'files' | 'misc'

export type CatalogueAuth =
  /**
   * The MCP authorization flow: discovery, dynamic client registration, PKCE. Some
   * services do not register clients by themselves (`clientIdRequired`): the person
   * creates an OAuth app in the vendor's developer settings (`developer`) with our
   * loopback redirect URI and pastes its client id (and secret, if it has one).
   */
  | { kind: 'oauth'; clientIdRequired?: true; clientSecretRequired?: true; issuer?: string; developer?: string }
  /** A key the person pastes; sent as a header or a query parameter. */
  | { kind: 'key'; header?: string; prefix?: string; query?: string; where: string }
  /** No credential at all. */
  | { kind: 'none' }
  /** Probe first: open if `initialize` answers, OAuth if it asks. */
  | { kind: 'auto' }

export interface CatalogueEntry {
  id: string
  name: string
  category: Category
  /** The Streamable HTTP endpoint. */
  url: string
  /** Only this exact previous catalogue address needs a new sign-in. */
  retiredUrl?: string
  auth: CatalogueAuth
  /** The vendor's page about the server, for the detail view. */
  docs: string
  /** One line, ours, in each language. */
  about: { en: string; zh: string; de: string }
  /** A simple-icons slug when the client has the mark; a letter mark otherwise. */
  icon?: string
  /** Brand colour for the letter mark / icon tint, `#rrggbb`. */
  color: string
}

export const CATALOGUE: CatalogueEntry[] = [
  // ---- work: notes, tasks, projects
  { id: 'notion', name: 'Notion', category: 'work', url: 'https://mcp.notion.com/mcp', auth: { kind: 'oauth' }, docs: 'https://developers.notion.com/docs/mcp', icon: 'notion', color: '#000000',
    about: { en: 'Search, read and write your pages and databases.', zh: '搜索、阅读和编辑你的页面与数据库。', de: 'Deine Seiten und Datenbanken durchsuchen, lesen und bearbeiten.' } },
  { id: 'linear', name: 'Linear', category: 'work', url: 'https://mcp.linear.app/mcp', auth: { kind: 'oauth' }, docs: 'https://linear.app/docs/mcp', icon: 'linear', color: '#5E6AD2',
    about: { en: 'Issues, projects and cycles: find, create and update them.', zh: '查找、创建和更新 issue、项目与周期。', de: 'Vorgänge, Projekte und Zyklen finden, anlegen und ändern.' } },
  { id: 'atlassian', name: 'Atlassian · Jira & Confluence', category: 'work', url: 'https://mcp.atlassian.com/v2/mcp', auth: { kind: 'oauth' }, docs: 'https://support.atlassian.com/rovo/docs/getting-started-with-the-atlassian-remote-mcp-server/', icon: 'atlassian', color: '#0052CC',
    about: { en: 'Jira issues and Confluence pages across your sites.', zh: '你各个站点里的 Jira 事项和 Confluence 页面。', de: 'Jira-Vorgänge und Confluence-Seiten auf allen deinen Sites.' } },
  { id: 'asana', name: 'Asana', category: 'work', url: 'https://mcp.asana.com/v2/mcp', retiredUrl: 'https://mcp.asana.com/mcp',
    auth: { kind: 'oauth', clientIdRequired: true, clientSecretRequired: true, issuer: 'https://app.asana.com', developer: 'https://app.asana.com/0/my-apps' },
    docs: 'https://developers.asana.com/docs/integrating-with-asanas-mcp-server', icon: 'asana', color: '#F06A6A',
    about: { en: 'Tasks, projects and goals. Requires the client ID and secret of your own Asana MCP app.', zh: '查看任务、项目与目标。需要你自己的 Asana MCP 应用的客户端 ID 和密钥。', de: 'Aufgaben, Projekte und Ziele. Braucht die Client-ID und das Client-Secret deiner eigenen MCP-App bei Asana.' } },
  { id: 'monday', name: 'monday.com', category: 'work', url: 'https://mcp.monday.com/mcp', auth: { kind: 'oauth' }, docs: 'https://developer.monday.com/apps/docs/mondaycom-mcp-integration', color: '#FF3D57',
    about: { en: 'Boards, items and updates.', zh: '看板、条目与更新。', de: 'Boards, Einträge und Updates.' } },
  { id: 'clickup', name: 'ClickUp', category: 'work', url: 'https://mcp.clickup.com/mcp', auth: { kind: 'oauth' }, docs: 'https://developer.clickup.com/', icon: 'clickup', color: '#7B68EE',
    about: { en: 'Tasks, lists, docs and comments.', zh: '任务、清单、文档与评论。', de: 'Aufgaben, Listen, Dokumente und Kommentare.' } },
  { id: 'todoist', name: 'Todoist', category: 'work', url: 'https://ai.todoist.net/mcp', auth: { kind: 'oauth' }, docs: 'https://developer.todoist.com/api/v1/#tag/MCP-Server', icon: 'todoist', color: '#E44332',
    about: { en: 'Your to-dos and projects.', zh: '你的待办与项目。', de: 'Deine Aufgaben und Projekte.' } },
  { id: 'airtable', name: 'Airtable', category: 'work', url: 'https://mcp.airtable.com/mcp', auth: { kind: 'oauth' }, docs: 'https://airtable.com/developers/web', icon: 'airtable', color: '#18BFFF',
    about: { en: 'Bases, tables and records.', zh: '数据库、表格与记录。', de: 'Bases, Tabellen und Datensätze.' } },
  { id: 'hubspot', name: 'HubSpot', category: 'work', url: 'https://mcp.hubspot.com/', auth: { kind: 'oauth', clientIdRequired: true, developer: 'https://developers.hubspot.com/' }, docs: 'https://developers.hubspot.com/mcp', icon: 'hubspot', color: '#FF7A59',
    about: { en: 'Contacts, companies, deals and tickets in your CRM.', zh: 'CRM 里的联系人、公司、交易与工单。', de: 'Kontakte, Firmen, Deals und Tickets in deinem CRM.' } },
  { id: 'attio', name: 'Attio', category: 'work', url: 'https://mcp.attio.com/mcp', auth: { kind: 'oauth' }, docs: 'https://docs.attio.com/', color: '#1C1C1C',
    about: { en: 'People, companies, deals and notes in your Attio CRM.', zh: 'Attio CRM 里的人、公司、交易与笔记。', de: 'Personen, Firmen, Deals und Notizen in deinem Attio-CRM.' } },
  { id: 'close', name: 'Close', category: 'work', url: 'https://mcp.close.com/mcp', auth: { kind: 'oauth' }, docs: 'https://developer.close.com/mcp/', color: '#1463FF',
    about: { en: 'Leads, opportunities and activities in Close CRM.', zh: 'Close CRM 里的线索、商机与活动。', de: 'Leads, Verkaufschancen und Aktivitäten im Close-CRM.' } },
  { id: 'intercom', name: 'Intercom', category: 'work', url: 'https://mcp.intercom.com/mcp', auth: { kind: 'auto' }, docs: 'https://developers.intercom.com/docs/guides/mcp', icon: 'intercom', color: '#6AFDEF',
    about: { en: 'Conversations, contacts and help-centre articles.', zh: '对话、联系人与帮助中心文章。', de: 'Gespräche, Kontakte und Artikel im Hilfebereich.' } },
  { id: 'fireflies', name: 'Fireflies.ai', category: 'work', url: 'https://api.fireflies.ai/mcp', auth: { kind: 'oauth' }, docs: 'https://docs.fireflies.ai/mcp', color: '#7A3FF2',
    about: { en: 'Meeting transcripts, summaries and action items.', zh: '会议转写、摘要与待办事项。', de: 'Mitschriften, Zusammenfassungen und Aufgaben aus Besprechungen.' } },
  { id: 'calcom', name: 'Cal.com', category: 'work', url: 'https://mcp.cal.com/mcp', auth: { kind: 'oauth' }, docs: 'https://cal.com/help/mcp', icon: 'caldotcom', color: '#292929',
    about: { en: 'Bookings, availability and event types.', zh: '预约、空闲时段与活动类型。', de: 'Buchungen, freie Zeiten und Terminarten.' } },

  // ---- talk
  { id: 'slack', name: 'Slack', category: 'talk', url: 'https://mcp.slack.com/mcp', auth: { kind: 'oauth', clientIdRequired: true, developer: 'https://api.slack.com/apps' }, docs: 'https://docs.slack.dev/ai/mcp-server/', color: '#4A154B',
    about: { en: 'Search and read channels and messages in your workspace.', zh: '搜索和阅读你工作区里的频道与消息。', de: 'Kanäle und Nachrichten in deinem Workspace durchsuchen und lesen.' } },
  { id: 'discord', name: 'Discord', category: 'talk', url: 'https://mcp.discord.com/mcp', auth: { kind: 'oauth', clientIdRequired: true, developer: 'https://discord.com/developers/applications' }, docs: 'https://discord.com/developers/docs/intro', icon: 'discord', color: '#5865F2',
    about: { en: 'Your servers and channels.', zh: '你的服务器与频道。', de: 'Deine Server und Kanäle.' } },

  // ---- dev
  { id: 'github', name: 'GitHub', category: 'dev', url: 'https://api.githubcopilot.com/mcp/', auth: { kind: 'oauth', clientIdRequired: true, developer: 'https://github.com/settings/developers' }, docs: 'https://github.com/github/github-mcp-server', icon: 'github', color: '#181717',
    about: { en: 'Repositories, issues, pull requests and code search.', zh: '仓库、issue、PR 与代码搜索。', de: 'Repositorys, Issues, Pull Requests und Codesuche.' } },
  { id: 'gitlab', name: 'GitLab', category: 'dev', url: 'https://gitlab.com/api/v4/mcp', auth: { kind: 'oauth' }, docs: 'https://docs.gitlab.com/user/gitlab_duo/model_context_protocol/mcp_server/', color: '#FC6D26',
    about: { en: 'Projects, issues, merge requests and pipelines on gitlab.com.', zh: 'gitlab.com 上的项目、议题、合并请求与流水线。', de: 'Projekte, Issues, Merge Requests und Pipelines auf gitlab.com.' } },
  { id: 'sentry', name: 'Sentry', category: 'dev', url: 'https://mcp.sentry.dev/mcp', auth: { kind: 'oauth' }, docs: 'https://docs.sentry.io/product/sentry-mcp/', icon: 'sentry', color: '#362D59',
    about: { en: 'Errors, issues and performance data from your projects.', zh: '你项目里的错误、问题与性能数据。', de: 'Fehler, Issues und Leistungsdaten deiner Projekte.' } },
  { id: 'logbrew', name: 'LogBrew', category: 'dev', url: 'https://logbrew.co/mcp', auth: { kind: 'oauth' }, docs: 'https://docs.logbrew.co/guides/mcp', color: '#3C2B24',
    about: { en: 'Errors, logs, traces and product analytics in one place.', zh: '错误、日志、链路追踪和产品分析，集中在一处查看。', de: 'Fehler, Logs, Traces und Produktanalyse an einem Ort.' } },
  { id: 'vercel', name: 'Vercel', category: 'dev', url: 'https://mcp.vercel.com', auth: { kind: 'oauth' }, docs: 'https://vercel.com/docs/mcp/vercel-mcp', icon: 'vercel', color: '#000000',
    about: { en: 'Projects, deployments and logs.', zh: '项目、部署与日志。', de: 'Projekte, Deployments und Logs.' } },
  { id: 'netlify', name: 'Netlify', category: 'dev', url: 'https://netlify-mcp.netlify.app/mcp', auth: { kind: 'oauth' }, docs: 'https://docs.netlify.com/build/build-with-ai/netlify-mcp-server/', icon: 'netlify', color: '#00C7B7',
    about: { en: 'Sites, deploys and environment variables.', zh: '站点、部署与环境变量。', de: 'Websites, Deployments und Umgebungsvariablen.' } },
  { id: 'railway', name: 'Railway', category: 'dev', url: 'https://mcp.railway.com/', auth: { kind: 'oauth' }, docs: 'https://docs.railway.com/reference/mcp-server', icon: 'railway', color: '#0B0D0E',
    about: { en: 'Projects, services and deployments.', zh: '项目、服务与部署。', de: 'Projekte, Dienste und Deployments.' } },
  { id: 'render', name: 'Render', category: 'dev', url: 'https://mcp.render.com/mcp', auth: { kind: 'oauth', clientIdRequired: true, developer: 'https://dashboard.render.com/' }, docs: 'https://render.com/docs/mcp-server', icon: 'render', color: '#46E3B7',
    about: { en: 'Services, deploys, logs and databases on Render.', zh: 'Render 上的服务、部署、日志与数据库。', de: 'Dienste, Deployments, Logs und Datenbanken bei Render.' } },
  { id: 'heroku', name: 'Heroku', category: 'dev', url: 'https://mcp.heroku.com/mcp', auth: { kind: 'key', header: 'Authorization', prefix: 'Bearer ', where: 'Account settings → API Key' }, docs: 'https://devcenter.heroku.com/articles/heroku-mcp-server', color: '#430098',
    about: { en: 'Apps, dynos, add-ons and logs.', zh: '应用、dyno、插件与日志。', de: 'Apps, Dynos, Add-ons und Logs.' } },
  { id: 'digitalocean', name: 'DigitalOcean', category: 'dev', url: 'https://mcp.digitalocean.com/mcp', auth: { kind: 'auto' }, docs: 'https://docs.digitalocean.com/reference/mcp/', icon: 'digitalocean', color: '#0080FF',
    about: { en: 'Droplets, apps and databases.', zh: 'Droplet、应用与数据库。', de: 'Droplets, Apps und Datenbanken.' } },
  { id: 'buildkite', name: 'Buildkite', category: 'dev', url: 'https://mcp.buildkite.com/mcp', auth: { kind: 'oauth' }, docs: 'https://buildkite.com/docs/apis/mcp-server', icon: 'buildkite', color: '#14CC80',
    about: { en: 'Pipelines, builds and test results.', zh: '流水线、构建与测试结果。', de: 'Pipelines, Builds und Testergebnisse.' } },
  { id: 'bitrise', name: 'Bitrise', category: 'dev', url: 'https://mcp.bitrise.io/mcp', auth: { kind: 'oauth', clientIdRequired: true, developer: 'https://app.bitrise.io/' }, docs: 'https://docs.bitrise.io/', icon: 'bitrise', color: '#683D87',
    about: { en: 'Apps, builds and artifacts.', zh: '应用、构建与产物。', de: 'Apps, Builds und Artefakte.' } },
  { id: 'semgrep', name: 'Semgrep', category: 'dev', url: 'https://mcp.semgrep.ai/mcp', auth: { kind: 'oauth' }, docs: 'https://semgrep.dev/docs/mcp', color: '#2ACFA6',
    about: { en: 'Scan code for security findings.', zh: '扫描代码里的安全问题。', de: 'Code auf Sicherheitslücken prüfen.' } },
  { id: 'postman', name: 'Postman', category: 'dev', url: 'https://mcp.postman.com/mcp', auth: { kind: 'oauth' }, docs: 'https://learning.postman.com/docs/postman-ai-agent-builder/mcp-requests/overview/', icon: 'postman', color: '#FF6C37',
    about: { en: 'Collections, environments and requests.', zh: '集合、环境与请求。', de: 'Sammlungen, Umgebungen und Anfragen.' } },
  { id: 'jam', name: 'Jam', category: 'dev', url: 'https://mcp.jam.dev/mcp', auth: { kind: 'oauth' }, docs: 'https://jam.dev/docs/debug-a-jam/mcp', color: '#7C3AED',
    about: { en: 'Bug reports with their console, network and video.', zh: '带控制台、网络和录屏的 bug 报告。', de: 'Fehlerberichte mit Konsole, Netzwerk und Video.' } },
  { id: 'stytch', name: 'Stytch', category: 'dev', url: 'https://mcp.stytch.dev/mcp', auth: { kind: 'oauth' }, docs: 'https://stytch.com/docs/workspace-management/stytch-mcp', color: '#19303D',
    about: { en: 'Your Stytch projects and their settings.', zh: '你的 Stytch 项目与设置。', de: 'Deine Stytch-Projekte und ihre Einstellungen.' } },
  { id: 'honeycomb', name: 'Honeycomb', category: 'dev', url: 'https://mcp.honeycomb.io/mcp', auth: { kind: 'oauth' }, docs: 'https://docs.honeycomb.io/integrations/mcp/', color: '#F6A914',
    about: { en: 'Query your traces, metrics and triggers.', zh: '查询你的链路、指标与触发器。', de: 'Deine Traces, Metriken und Auslöser abfragen.' } },
  { id: 'pagerduty', name: 'PagerDuty', category: 'dev', url: 'https://mcp.pagerduty.com/mcp', auth: { kind: 'oauth', clientIdRequired: true, developer: 'https://developer.pagerduty.com/' }, docs: 'https://developer.pagerduty.com/docs/mcp-server', icon: 'pagerduty', color: '#06AC38',
    about: { en: 'Incidents, services and who is on call.', zh: '事故、服务与当前值班。', de: 'Störungen, Dienste und wer Bereitschaft hat.' } },
  { id: 'cf-bindings', name: 'Cloudflare Workers', category: 'dev', url: 'https://bindings.mcp.cloudflare.com/mcp', auth: { kind: 'oauth' }, docs: 'https://developers.cloudflare.com/agents/model-context-protocol/mcp-servers-for-cloudflare/', icon: 'cloudflare', color: '#F38020',
    about: { en: 'Workers, KV, R2 and D1 in your account.', zh: '你账户里的 Workers、KV、R2 与 D1。', de: 'Workers, KV, R2 und D1 in deinem Konto.' } },
  { id: 'cf-observability', name: 'Cloudflare Observability', category: 'dev', url: 'https://observability.mcp.cloudflare.com/mcp', auth: { kind: 'oauth' }, docs: 'https://developers.cloudflare.com/agents/model-context-protocol/mcp-servers-for-cloudflare/', icon: 'cloudflare', color: '#F38020',
    about: { en: 'Logs and analytics of your Workers.', zh: '你的 Workers 的日志与分析。', de: 'Logs und Auswertungen deiner Workers.' } },
  { id: 'cf-radar', name: 'Cloudflare Radar', category: 'data', url: 'https://radar.mcp.cloudflare.com/mcp', auth: { kind: 'oauth' }, docs: 'https://developers.cloudflare.com/agents/model-context-protocol/mcp-servers-for-cloudflare/', icon: 'cloudflare', color: '#F38020',
    about: { en: 'Internet traffic trends, outages and URL scans.', zh: '互联网流量趋势、故障与 URL 扫描。', de: 'Trends im Internetverkehr, Ausfälle und URL-Prüfungen.' } },
  { id: 'cf-browser', name: 'Cloudflare Browser Rendering', category: 'dev', url: 'https://browser.mcp.cloudflare.com/mcp', auth: { kind: 'oauth' }, docs: 'https://developers.cloudflare.com/agents/model-context-protocol/mcp-servers-for-cloudflare/', icon: 'cloudflare', color: '#F38020',
    about: { en: 'Fetch pages, take screenshots, turn pages into Markdown.', zh: '抓取网页、截图、把页面转成 Markdown。', de: 'Seiten abrufen, Screenshots machen, Seiten in Markdown umwandeln.' } },
  { id: 'cf-docs', name: 'Cloudflare Docs', category: 'dev', url: 'https://docs.mcp.cloudflare.com/mcp', auth: { kind: 'none' }, docs: 'https://developers.cloudflare.com/agents/model-context-protocol/mcp-servers-for-cloudflare/', icon: 'cloudflare', color: '#F38020',
    about: { en: "Cloudflare's documentation, searchable.", zh: 'Cloudflare 的文档，可搜索。', de: 'Die Dokumentation von Cloudflare, durchsuchbar.' } },
  { id: 'mslearn', name: 'Microsoft Learn', category: 'dev', url: 'https://learn.microsoft.com/api/mcp', auth: { kind: 'none' }, docs: 'https://learn.microsoft.com/training/support/mcp', color: '#0078D4',
    about: { en: "Microsoft's documentation and code samples.", zh: '微软的文档与代码示例。', de: 'Dokumentation und Codebeispiele von Microsoft.' } },
  { id: 'deepwiki', name: 'DeepWiki', category: 'dev', url: 'https://mcp.deepwiki.com/mcp', auth: { kind: 'none' }, docs: 'https://docs.devin.ai/work-with-devin/deepwiki-mcp', color: '#1D4ED8',
    about: { en: 'Ask questions about any public GitHub repository.', zh: '就任何公开的 GitHub 仓库提问。', de: 'Fragen zu jedem öffentlichen GitHub-Repository stellen.' } },
  { id: 'context7', name: 'Context7', category: 'dev', url: 'https://mcp.context7.com/mcp', auth: { kind: 'auto' }, docs: 'https://context7.com/docs', color: '#111827',
    about: { en: 'Up-to-date documentation for libraries and frameworks.', zh: '各种库与框架的最新文档。', de: 'Aktuelle Dokumentation zu Bibliotheken und Frameworks.' } },

  // ---- data: databases and platforms
  { id: 'supabase', name: 'Supabase', category: 'data', url: 'https://mcp.supabase.com/mcp', auth: { kind: 'oauth' }, docs: 'https://supabase.com/docs/guides/getting-started/mcp', icon: 'supabase', color: '#3FCF8E',
    about: { en: 'Projects, tables, SQL and edge functions.', zh: '项目、表、SQL 与边缘函数。', de: 'Projekte, Tabellen, SQL und Edge Functions.' } },
  { id: 'neon', name: 'Neon', category: 'data', url: 'https://mcp.neon.tech/mcp', auth: { kind: 'oauth' }, docs: 'https://neon.com/docs/ai/neon-mcp-server', icon: 'neon', color: '#00E599',
    about: { en: 'Postgres projects, branches and queries.', zh: 'Postgres 项目、分支与查询。', de: 'Postgres-Projekte, Branches und Abfragen.' } },
  { id: 'prisma', name: 'Prisma Postgres', category: 'data', url: 'https://mcp.prisma.io/mcp', auth: { kind: 'oauth' }, docs: 'https://www.prisma.io/docs/postgres/integrations/mcp-server', icon: 'prisma', color: '#2D3748',
    about: { en: 'Your Prisma Postgres databases.', zh: '你的 Prisma Postgres 数据库。', de: 'Deine Datenbanken bei Prisma Postgres.' } },
  { id: 'algolia', name: 'Algolia', category: 'data', url: 'https://mcp.algolia.com/mcp', auth: { kind: 'oauth' }, docs: 'https://www.algolia.com/doc/', icon: 'algolia', color: '#003DFF',
    about: { en: 'Indices, records and search analytics.', zh: '索引、记录与搜索分析。', de: 'Indizes, Datensätze und Auswertung der Suche.' } },
  { id: 'octagon', name: 'Octagon', category: 'data', url: 'https://mcp.octagonagents.com/mcp', auth: { kind: 'oauth' }, docs: 'https://docs.octagonagents.com/guide/mcp-server.html', color: '#0F172A',
    about: { en: 'Financial filings, earnings and market research.', zh: '财报、公告与市场研究。', de: 'Finanzberichte, Quartalszahlen und Marktforschung.' } },
  { id: 'audioscrape', name: 'Audioscrape', category: 'data', url: 'https://mcp.audioscrape.com', auth: { kind: 'oauth' }, docs: 'https://www.audioscrape.com/mcp', color: '#0EA5E9',
    about: { en: 'Search what was said in podcasts and public meetings.', zh: '搜索播客和公开会议里说过的话。', de: 'Durchsuchen, was in Podcasts und öffentlichen Sitzungen gesagt wurde.' } },

  // ---- design
  { id: 'figma', name: 'Figma', category: 'design', url: 'https://mcp.figma.com/mcp', auth: { kind: 'oauth' }, docs: 'https://help.figma.com/hc/en-us/articles/32132100833559', icon: 'figma', color: '#F24E1E',
    about: { en: 'Design files, frames and their code context.', zh: '设计文件、画板与它们的代码上下文。', de: 'Designdateien, Frames und ihr Code-Kontext.' } },
  { id: 'miro', name: 'Miro', category: 'design', url: 'https://mcp.miro.com/mcp', auth: { kind: 'oauth' }, docs: 'https://developers.miro.com/docs/miro-mcp', color: '#FFD02F',
    about: { en: 'Your boards: read, add and arrange what is on them.', zh: '你的白板：读取、添加和整理上面的内容。', de: 'Deine Boards: lesen, ergänzen und ordnen, was darauf steht.' } },
  { id: 'canva', name: 'Canva', category: 'design', url: 'https://mcp.canva.com/mcp', auth: { kind: 'oauth' }, docs: 'https://www.canva.dev/docs/connect/canva-mcp-server-setup/', color: '#00C4CC',
    about: { en: 'Create, search and export designs.', zh: '创建、搜索和导出设计。', de: 'Designs erstellen, suchen und exportieren.' } },
  { id: 'levea', name: 'Levea', category: 'design', url: 'https://api.livecore.ai/api/v1/misc/mcp', auth: { kind: 'oauth' }, docs: 'https://github.com/brajendrak00068/agentic-ai-video-production/blob/main/mcp-server/README.md', color: '#7C3AED',
    about: { en: 'Edit videos, add captions and export MP4 files.', zh: '剪辑视频、添加字幕并导出 MP4 文件。', de: 'Videos schneiden, Untertitel hinzufügen und als MP4 exportieren.' } },
  { id: 'webflow', name: 'Webflow', category: 'design', url: 'https://mcp.webflow.com/mcp', auth: { kind: 'oauth' }, docs: 'https://developers.webflow.com/data/docs/ai-tools', icon: 'webflow', color: '#146EF5',
    about: { en: 'Sites, pages and CMS collections.', zh: '站点、页面与 CMS 集合。', de: 'Websites, Seiten und CMS-Sammlungen.' } },
  { id: 'wix', name: 'Wix', category: 'design', url: 'https://mcp.wix.com/mcp', auth: { kind: 'oauth' }, docs: 'https://www.wix.com/studio/developers/mcp-server', icon: 'wix', color: '#0C6EFC',
    about: { en: 'Your Wix sites and their business data.', zh: '你的 Wix 站点及其业务数据。', de: 'Deine Wix-Websites und ihre Geschäftsdaten.' } },

  // ---- money
  { id: 'stripe', name: 'Stripe', category: 'money', url: 'https://mcp.stripe.com', auth: { kind: 'oauth' }, docs: 'https://docs.stripe.com/mcp', icon: 'stripe', color: '#635BFF',
    about: { en: 'Customers, payments, invoices and subscriptions.', zh: '客户、付款、账单与订阅。', de: 'Kunden, Zahlungen, Rechnungen und Abos.' } },
  { id: 'quickbooks', name: 'QuickBooks', category: 'money', url: 'https://mcp.quickbooks.intuit.com/mcp', auth: { kind: 'oauth' }, docs: 'https://developer.intuit.com/', color: '#2CA01C',
    about: { en: 'Invoices, customers, expenses and reports in your books.', zh: '账本里的发票、客户、支出与报表。', de: 'Rechnungen, Kunden, Ausgaben und Berichte aus deiner Buchhaltung.' } },
  { id: 'ynab', name: 'YNAB', category: 'money', url: 'https://api.ynab.com/mcp', auth: { kind: 'oauth' }, docs: 'https://api.ynab.com/', color: '#3B5BDB',
    about: { en: 'Your budgets, accounts and transactions.', zh: '你的预算、账户与交易记录。', de: 'Deine Budgets, Konten und Buchungen.' } },
  { id: 'paypal', name: 'PayPal', category: 'money', url: 'https://mcp.paypal.com/mcp', auth: { kind: 'oauth' }, docs: 'https://developer.paypal.com/tools/mcp-server/', icon: 'paypal', color: '#003087',
    about: { en: 'Invoices, orders, subscriptions and disputes.', zh: '账单、订单、订阅与争议。', de: 'Rechnungen, Bestellungen, Abos und Streitfälle.' } },
  { id: 'square', name: 'Square', category: 'money', url: 'https://mcp.squareup.com/mcp', auth: { kind: 'oauth' }, docs: 'https://developer.squareup.com/docs/mcp', icon: 'square', color: '#3E4348',
    about: { en: 'Payments, orders, catalog and customers.', zh: '收款、订单、商品目录与顾客。', de: 'Zahlungen, Bestellungen, Katalog und Kunden.' } },
  { id: 'dodo', name: 'Dodo Payments', category: 'money', url: 'https://mcp.dodopayments.com/mcp', auth: { kind: 'oauth' }, docs: 'https://docs.dodopayments.com/developer-resources/mcp-server', color: '#FF6B35',
    about: { en: 'Products, payments and subscriptions.', zh: '商品、付款与订阅。', de: 'Produkte, Zahlungen und Abos.' } },
  // ---- files
  { id: 'dropbox', name: 'Dropbox', category: 'files', url: 'https://mcp.dropbox.com/mcp', auth: { kind: 'oauth' }, docs: 'https://www.dropbox.com/developers', icon: 'dropbox', color: '#0061FF',
    about: { en: 'Search and read the files in your Dropbox.', zh: '搜索和阅读 Dropbox 里的文件。', de: 'Die Dateien in deiner Dropbox durchsuchen und lesen.' } },
  { id: 'box', name: 'Box', category: 'files', url: 'https://mcp.box.com', auth: { kind: 'oauth', clientIdRequired: true, developer: 'https://app.box.com/developers/console' }, docs: 'https://developer.box.com/guides/box-mcp/remote/', icon: 'box', color: '#0061D5',
    about: { en: 'Files, folders and their contents in Box.', zh: 'Box 里的文件、文件夹与内容。', de: 'Dateien, Ordner und ihr Inhalt in Box.' } },
  { id: 'egnyte', name: 'Egnyte', category: 'files', url: 'https://mcp-server.egnyte.com/mcp', auth: { kind: 'oauth' }, docs: 'https://developers.egnyte.com/docs/mcp', color: '#00A0DF',
    about: { en: 'Search, read and upload in your Egnyte.', zh: '在 Egnyte 里搜索、阅读和上传。', de: 'In deinem Egnyte suchen, lesen und hochladen.' } },

  // ---- search and the web
  { id: 'exa', name: 'Exa', category: 'search', url: 'https://mcp.exa.ai/mcp', auth: { kind: 'none' }, docs: 'https://docs.exa.ai/reference/exa-mcp', color: '#1F2937',
    about: { en: 'Web search and page contents built for agents.', zh: '面向智能体的网页搜索与正文抓取。', de: 'Websuche und Seiteninhalte, gemacht für Agenten.' } },
  { id: 'tavily', name: 'Tavily', category: 'search', url: 'https://mcp.tavily.com/mcp/', auth: { kind: 'oauth' }, docs: 'https://docs.tavily.com/documentation/mcp', color: '#0F766E',
    about: { en: 'Search, extract and crawl the web.', zh: '搜索、提取与爬取网页。', de: 'Das Web durchsuchen, auslesen und crawlen.' } },
  { id: 'firecrawl', name: 'Firecrawl', category: 'search', url: 'https://mcp.firecrawl.dev/mcp', auth: { kind: 'none' }, docs: 'https://docs.firecrawl.dev/mcp-server', color: '#FF6A00',
    about: { en: 'Scrape and crawl sites into clean text.', zh: '把网站抓取、爬取成干净的文本。', de: 'Websites auslesen und crawlen, als sauberer Text.' } },
  { id: 'apify', name: 'Apify', category: 'search', url: 'https://mcp.apify.com/', auth: { kind: 'key', header: 'Authorization', prefix: 'Bearer ', where: 'Console → Settings → API & Integrations' }, docs: 'https://docs.apify.com/platform/integrations/mcp', color: '#FF9012',
    about: { en: 'Thousands of scrapers and automations as tools.', zh: '上千个抓取器与自动化，作为工具使用。', de: 'Tausende Scraper und Automatisierungen als Werkzeuge.' } },
  { id: 'simplescraper', name: 'Simplescraper', category: 'search', url: 'https://mcp.simplescraper.io/mcp', auth: { kind: 'oauth' }, docs: 'https://simplescraper.io/docs/mcp', color: '#2563EB',
    about: { en: 'Scrape pages and run your saved recipes.', zh: '抓取页面并运行你保存的抓取方案。', de: 'Seiten auslesen und deine gespeicherten Rezepte ausführen.' } },
  { id: 'globalping', name: 'Globalping', category: 'search', url: 'https://mcp.globalping.dev/mcp', auth: { kind: 'oauth' }, docs: 'https://github.com/jsdelivr/globalping-mcp-server', color: '#17D4A7',
    about: { en: 'Ping, traceroute and DNS from probes around the world.', zh: '从世界各地的探针发起 ping、traceroute 与 DNS 查询。', de: 'Ping, Traceroute und DNS von Messpunkten in aller Welt.' } },
  { id: 'huggingface', name: 'Hugging Face', category: 'search', url: 'https://huggingface.co/mcp', auth: { kind: 'none' }, docs: 'https://huggingface.co/settings/mcp', icon: 'huggingface', color: '#FFD21E',
    about: { en: 'Models, datasets, papers and Spaces on the Hub.', zh: 'Hub 上的模型、数据集、论文与 Spaces。', de: 'Modelle, Datensätze, Papers und Spaces auf dem Hub.' } },
  { id: 'amap', name: '高德地图 Amap', category: 'search', url: 'https://mcp.amap.com/mcp', auth: { kind: 'key', query: 'key', where: 'console.amap.com → 应用管理 → Web服务 Key' }, docs: 'https://lbs.amap.com/api/mcp-server/summary', color: '#1E88E5',
    about: { en: 'Places, routes, geocoding and weather in China.', zh: '地点、路线、地理编码与天气。', de: 'Orte, Routen, Geokodierung und Wetter in China.' } },
  { id: 'zhipu-search', name: '智谱 Web Search', category: 'search', url: 'https://open.bigmodel.cn/api/mcp/web_search/mcp', auth: { kind: 'key', header: 'Authorization', prefix: 'Bearer ', where: 'open.bigmodel.cn → API Keys' }, docs: 'https://docs.bigmodel.cn/cn/guide/tools/web-search', color: '#3859FF',
    about: { en: "Web search through Zhipu's search tool.", zh: '通过智谱的搜索工具搜索网页。', de: 'Websuche mit dem Suchwerkzeug von Zhipu.' } },
  // Runs of tools, chat, images and embeddings are billed to the person's AI/ML API account; finding
  // tools and models and checking the balance are free.
  { id: 'aimlapi', name: 'AI/ML API', category: 'search', url: 'https://mcp.aimlapi.com/mcp', auth: { kind: 'oauth' }, docs: 'https://docs.aimlapi.com/quickstart/mcp', color: '#0B0B0F',
    about: { en: 'Web search, pages as Markdown, documents, social data and AI models; runs are billed to your AI/ML API account.', zh: '网页搜索、网页转 Markdown、文档解析、社交平台数据和 AI 模型；运行按次计入你的 AI/ML API 账户。', de: 'Websuche, Seiten als Markdown, Dokumente, Daten aus sozialen Netzen und KI-Modelle; abgerechnet wird über dein Konto bei AI/ML API.' } },

  // ---- misc
  { id: 'telnyx', name: 'Telnyx', category: 'talk', url: 'https://api.telnyx.com/v2/mcp', auth: { kind: 'key', header: 'Authorization', prefix: 'Bearer ', where: 'Mission Control → API Keys' }, docs: 'https://developers.telnyx.com/development/mcp', color: '#00C08B',
    about: { en: 'Numbers, messaging and calls on Telnyx.', zh: 'Telnyx 上的号码、短信与通话。', de: 'Nummern, Nachrichten und Anrufe bei Telnyx.' } },
  { id: 'turkish-airlines', name: 'Turkish Airlines', category: 'misc', url: 'https://mcp.turkishtechlab.com/mcp', auth: { kind: 'oauth' }, docs: 'https://mcp.turkishtechlab.com/', icon: 'turkishairlines', color: '#C70A0C',
    about: { en: 'Flights, bookings and Miles&Smiles.', zh: '航班、订票与 Miles&Smiles。', de: 'Flüge, Buchungen und Miles&Smiles.' } },
  { id: 'oura', name: 'Oura', category: 'misc', url: 'https://api.ouraring.com/v2/mcp', auth: { kind: 'oauth' }, docs: 'https://cloud.ouraring.com/docs/', color: '#2D2D2D',
    about: { en: 'Your sleep, readiness and activity from the ring.', zh: '来自戒指的睡眠、恢复与活动数据。', de: 'Schlaf, Tagesform und Aktivität von deinem Ring.' } },
  { id: 'mercadopago', name: 'Mercado Pago', category: 'money', url: 'https://mcp.mercadopago.com/mcp', auth: { kind: 'key', header: 'Authorization', prefix: 'Bearer ', where: 'Your Developers panel → Credentials → Access token' }, docs: 'https://www.mercadopago.com/developers/en/docs/mcp-server', icon: 'mercadopago', color: '#009EE3',
    about: { en: 'Payments and the developer documentation.', zh: '收款与开发者文档。', de: 'Zahlungen und die Entwicklerdokumentation.' } },
  { id: 'mercadolibre', name: 'Mercado Libre', category: 'money', url: 'https://mcp.mercadolibre.com/mcp', auth: { kind: 'key', header: 'Authorization', prefix: 'Bearer ', where: 'Developers panel → Access token' }, docs: 'https://developers.mercadolibre.com/en_us/mcp-server', color: '#FFE600',
    about: { en: 'Listings, orders and the developer documentation.', zh: '商品、订单与开发者文档。', de: 'Angebote, Bestellungen und die Entwicklerdokumentation.' } },
]

/**
 * Services people run themselves. The always-on server connects to them (they live in its network);
 * the desktop and the phones do not list them. Two ways in: the service has an MCP endpoint of its
 * own (`path` below its address, a bearer token), or a published Node program speaks for it, which
 * the server installs at exactly this version and starts without access to anything but its folder.
 * Before raising a version, read what changed in the package.
 */
export interface SelfHostedEntry {
  id: string
  name: string
  about: { en: string; zh: string; de: string }
  /** The page that says how to switch it on. */
  docs: string
  /** Where the key is made. */
  where: string
  /** An address as people type it. */
  example: string
  path?: string
  /** The tools to offer the model, when the server has many more than an assistant needs. */
  tools?: string[]
  npm?: { package: string; version: string; main: string; env: { address: string; key: string; extra?: Record<string, string> } }
}

export const SELF_HOSTED: SelfHostedEntry[] = [
  { id: 'home-assistant', name: 'Home Assistant', path: '/api/mcp', example: 'http://homeassistant.local:8123', docs: 'https://www.home-assistant.io/integrations/mcp_server/', where: 'Add the integration “Model Context Protocol Server”, then Profile → Security → Long-lived access tokens',
    about: { en: 'Your home: read states and switch what you expose to assistants.', zh: '你的家：读取状态，并控制你开放给助手的设备。', de: 'Dein Zuhause: Zustände lesen und schalten, was du für Assistenten freigibst.' } },
  { id: 'opentodo', name: 'OpenTodo', path: '/mcp', example: 'https://todo.example.org', docs: 'https://github.com/OpenTodoApp/OpenTodo/blob/main/docs/mcp.md', where: 'Settings → AI → AI apps: allow AI apps to connect, then create a token there',
    about: { en: 'Your tasks and projects; it makes changes only with a token that allows them.', zh: '你的任务与项目；只有令牌允许时才会修改。', de: 'Deine Aufgaben und Projekte; Änderungen macht er nur mit einem Token, das sie erlaubt.' } },
  { id: 'paperless', name: 'Paperless-ngx', example: 'http://192.168.1.10:8000', docs: 'https://github.com/baruchiro/paperless-mcp', where: 'Your name at the top right → My Profile → API token',
    npm: { package: '@baruchiro/paperless-mcp', version: '2.3.1', main: 'build/index.js', env: { address: 'PAPERLESS_URL', key: 'PAPERLESS_API_KEY' } },
    tools: ['search_documents', 'query_documents', 'get_document', 'get_document_content', 'post_document', 'update_document', 'list_tags', 'create_tag', 'list_correspondents', 'create_correspondent', 'list_document_types', 'create_document_type'],
    about: { en: 'Find, read and file your scanned documents.', zh: '查找、阅读和整理你扫描的文档。', de: 'Deine gescannten Dokumente finden, lesen und ablegen.' } },
  { id: 'audiobookshelf', name: 'Audiobookshelf', example: 'http://192.168.1.10:13378', docs: 'https://github.com/ni-c/audiobookshelf-mcp', where: 'Settings → Users → API Keys (Audiobookshelf 2.26 or newer)',
    npm: { package: 'audiobookshelf-mcp', version: '0.4.0', main: 'dist/index.js', env: { address: 'AUDIOBOOKSHELF_URL', key: 'AUDIOBOOKSHELF_API_KEY', extra: { AUDIOBOOKSHELF_ALLOW_TOOLS: 'essential' } } },
    about: { en: 'Your audiobooks and podcasts, and where you stopped listening.', zh: '你的有声书与播客，以及上次听到哪里。', de: 'Deine Hörbücher und Podcasts, und wo du aufgehört hast.' } },
  { id: 'miniflux', name: 'Miniflux', example: 'http://192.168.1.10:8080', docs: 'https://github.com/tan-yong-sheng/miniflux-mcp', where: 'Settings → API Keys',
    npm: { package: 'miniflux-mcp', version: '0.0.12', main: 'dist/server.js', env: { address: 'MINIFLUX_BASE_URL', key: 'MINIFLUX_TOKEN' } },
    about: { en: 'Your feeds and their articles, read only.', zh: '你的订阅源与文章，只读。', de: 'Deine Feeds und ihre Artikel, nur zum Lesen.' } },
  { id: 'emby', name: 'Emby', path: '/mcp', example: 'http://192.168.1.10:8080', docs: 'https://github.com/mattoddie/emby-mcp', where: 'Emby needs the companion container emby-mcp; the address and the token are the ones you gave that container',
    about: { en: 'Your films and series: what is new, unwatched or playing.', zh: '你的影片与剧集：新增、未看与正在播放。', de: 'Deine Filme und Serien: was neu ist, noch nicht gesehen oder gerade läuft.' } },
]

export const CATEGORY_ORDER: Category[] = ['work', 'talk', 'files', 'dev', 'data', 'design', 'money', 'search', 'misc']

export function catalogueEntry(id: string, savedUrl?: string): CatalogueEntry | undefined {
  const entry = CATALOGUE.find((e) => e.id === id)
  // A user-edited endpoint is not a target for the replacement service's credentials.
  if (entry?.retiredUrl && savedUrl !== undefined && savedUrl !== entry.retiredUrl && savedUrl !== entry.url) return undefined
  return entry
}
