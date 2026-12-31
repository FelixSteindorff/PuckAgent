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
  | { kind: 'oauth'; clientIdRequired?: true; clientSecretRequired?: true; issuer?: string; developer?: string; setup?: AppSetup; scopes?: AccessScopes; provider?: Provider; params?: Record<string, string> }
  /** A key the person pastes; sent as a header or a query parameter. */
  | { kind: 'key'; header?: string; prefix?: string; query?: string; where: string }
  /** No credential at all. */
  | { kind: 'none' }
  /** Probe first: open if `initialize` answers, OAuth if it asks. */
  | { kind: 'auto' }

/** Who keeps the app of one's own, where several services share one: it is entered once for all of them. */
export interface Provider { id: string; name: string }

/** How far a connection may go: read only, or also change and send. Reading is the default. */
export type Access = 'read' | 'write'

/** What to ask the vendor for. Only where its documentation names the scopes of each tool. */
export type AccessScopes = Record<Access, string[]>

/**
 * Creating the app of one's own at a vendor, step by step. `link` opens the right page;
 * where the vendor takes a prefilled form it differs by access, and `{callback}`, `{origin}`
 * and `{name}` in it are replaced, percent-encoded, by the client that shows it.
 */
export interface AppSetup {
  link: Record<Access, string>
  /** The vendor sends the code only to https: not to a phone or a desktop app. */
  httpsOnly?: true
  /** The vendor takes only addresses with a public name, or this very machine: no numbers, no `.local`. */
  publicName?: true
  steps: { en: string[]; zh: string[]; de: string[] }
}

const same = (url: string): Record<Access, string> => ({ read: url, write: url })

const SLACK_READ = ['search:read.public', 'search:read.private', 'search:read.mpim', 'search:read.im', 'search:read.files', 'search:read.users', 'files:read', 'emoji:read', 'channels:history', 'groups:history', 'mpim:history', 'im:history', 'channels:read', 'groups:read', 'mpim:read', 'im:read', 'reactions:read', 'pins:read', 'canvases:read', 'users:read', 'users:read.email', 'lists:read', 'todos:read']
const SLACK_WRITE = [...SLACK_READ, 'chat:write', 'channels:write', 'groups:write', 'im:write', 'mpim:write', 'reactions:write', 'pins:write', 'canvases:write', 'lists:write', 'todos:write', 'files:write']
const slackApp = (user: string[]): string => 'https://api.slack.com/apps?new_app=1&manifest_json=' + encodeURIComponent(JSON.stringify({
  display_information: { name: 'Puck' },
  oauth_config: { redirect_urls: ['CALLBACK'], scopes: { user } },
  settings: { org_deploy_enabled: false, socket_mode_enabled: false, token_rotation_enabled: true },
})).replace('CALLBACK', '{callback}')

const githubApp = (access: Access): string => 'https://github.com/settings/apps/new?name={name}&url={origin}&callback_urls[]={callback}&public=false&webhook_active=false&actions=read'
  + ['contents', 'issues', 'pull_requests', 'discussions'].map((p) => `&${p}=${access}`).join('')

/** `params` below: without them Google gives no lasting access, and the sign-in ends after an hour. */
const GOOGLE_PARAMS = { access_type: 'offline', prompt: 'consent' }
const GOOGLE = { id: 'google', name: 'Google' }
const google = (...names: string[]): string[] => names.map((name) => `https://www.googleapis.com/auth/${name}`)

const SETUP = {
  // "Personal mode": the app belongs to one Google account, needs no review and does not expire after a week
  google: {
    publicName: true,
    link: same('https://console.cloud.google.com/auth/overview/personal?apis=ws,wsmcp,tasksmcp&clientType=web&isAgent=true'),
    steps: {
      en: ['Open the page below and sign in with the Google account Puck should use. Only this account can sign in to the app later.', 'Keep the project Google suggests or create a new one. The type is “Web application”.', 'Enter a name. Under “Authorized redirect URIs”, press “Add URI” and paste the redirect address from here.', '“Use this client for an AI-powered agent” has to be ticked. Otherwise Google turns Puck away after the sign-in.', 'Agree to the terms and press “Continue”. Copy the “Client ID” and the “Client secret” into the fields here at once. Google shows the secret only this time.', 'Come back here and sign in. It can take a few minutes until Google knows the new app. This one app is enough for Gmail, Calendar, Drive and Contacts.'],
      zh: ['打开下面的页面，用 Puck 要使用的 Google 账户登录。以后只有这个账户能登录这个应用。', '使用 Google 建议的项目，或新建一个。类型是“Web application”。', '输入名称。在“Authorized redirect URIs”下按“Add URI”，粘贴这里的回调地址。', '必须勾选“Use this client for an AI-powered agent”，否则登录后 Google 会拒绝 Puck。', '同意条款并按“Continue”。马上把“Client ID”和“Client secret”复制到这里，Google 只显示这一次密钥。', '回到这里登录。Google 可能要几分钟才认识新应用。Gmail、日历、云端硬盘和通讯录共用这一个应用。'],
      de: ['Öffne die Seite unten und melde dich mit dem Google-Konto an, das Puck nutzen soll. Nur dieses Konto kann sich später bei der App anmelden.', 'Behalte das Projekt, das Google vorschlägt, oder lege ein neues an. Die Art ist „Webanwendung“ (Web application).', 'Gib einen Namen ein. Füge bei den autorisierten Weiterleitungs-URIs (Authorized redirect URIs) einen URI hinzu, und zwar die Rücksprungadresse von hier.', 'Das Kontrollkästchen „Use this client for an AI-powered agent“ muss aktiviert sein. Sonst weist Google Puck nach der Anmeldung ab.', 'Stimme den Bedingungen zu und geh weiter (Continue). Kopiere Client-ID und Clientschlüssel (Client secret) sofort in die Felder hier. Google zeigt den Schlüssel nur dieses eine Mal.', 'Komm hierher zurück und melde dich an. Es kann ein paar Minuten dauern, bis Google die neue App kennt. Diese eine App reicht für Gmail, Kalender, Drive und Kontakte.'],
    },
  },
  github: {
    link: { read: githubApp('read'), write: githubApp('write') },
    steps: {
      en: ['Open the page below and sign in to GitHub. The name, the redirect address and the permissions are already filled in.', 'At the end of that page, press “Create GitHub App”.', 'The next page shows the “Client ID” near the top. Copy it into the field here.', 'Under “Client secrets”, press “Generate a new client secret” and copy it here at once. GitHub shows it only this time.', 'In the menu of the app, open “Install App”, install it for your account and choose the repositories Puck may see.', 'Come back here and sign in.'],
      zh: ['打开下面的页面并登录 GitHub。名称、回调地址和权限都已填好。', '在页面末尾按“Create GitHub App”。', '下一页靠上的位置有“Client ID”，把它复制到这里。', '在“Client secrets”下按“Generate a new client secret”，马上复制到这里，GitHub 只显示这一次。', '在应用的菜单里打开“Install App”，安装到你的账户，并选择 Puck 可以看到的仓库。', '回到这里登录。'],
      de: ['Öffne die Seite unten und melde dich bei GitHub an. Name, Rücksprungadresse und Rechte sind schon ausgefüllt.', 'Drücke am Ende der Seite auf „Create GitHub App“.', 'Auf der nächsten Seite steht weit oben die „Client ID“. Kopiere sie in das Feld hier.', 'Drücke unter „Client secrets“ auf „Generate a new client secret“ und kopiere das Secret sofort hierher. GitHub zeigt es nur dieses eine Mal.', 'Öffne im Menü der App „Install App“, installiere sie für dein Konto und wähle die Repositorys, die Puck sehen darf.', 'Komm hierher zurück und melde dich an.'],
    },
  },
  slack: {
    httpsOnly: true,
    link: { read: slackApp(SLACK_READ), write: slackApp(SLACK_WRITE) },
    steps: {
      en: ['Open the page below and sign in to Slack. The redirect address and the permissions are already filled in.', 'Choose your workspace, press “Next” and then “Create”.', 'In the menu, open “Agents” and turn on “Slack Model Context Protocol (MCP) Server”.', 'Open “Basic Information”. Under “App Credentials”, copy the “Client ID” and the “Client Secret” into the fields here.', 'Come back here and sign in. In a workspace run by others, an administrator may have to approve the app first.'],
      zh: ['打开下面的页面并登录 Slack。回调地址和权限都已填好。', '选择你的工作区，按“Next”，再按“Create”。', '在菜单里打开“Agents”，开启“Slack Model Context Protocol (MCP) Server”。', '打开“Basic Information”，在“App Credentials”下把“Client ID”和“Client Secret”复制到这里。', '回到这里登录。如果工作区由别人管理，可能要先由管理员批准这个应用。'],
      de: ['Öffne die Seite unten und melde dich bei Slack an. Rücksprungadresse und Rechte sind schon ausgefüllt.', 'Wähle deinen Workspace, drücke auf „Next“ und dann auf „Create“.', 'Öffne im Menü „Agents“ und schalte „Slack Model Context Protocol (MCP) Server“ ein.', 'Öffne „Basic Information“. Kopiere unter „App Credentials“ die „Client ID“ und das „Client Secret“ in die Felder hier.', 'Komm hierher zurück und melde dich an. Verwaltet jemand anderes den Workspace, muss die App dort eventuell erst freigegeben werden.'],
    },
  },
  discord: {
    link: same('https://discord.com/developers/applications'),
    steps: {
      en: ['Open the page below and sign in to Discord.', 'Press “New Application”, enter a name and create it.', 'In the menu, open “OAuth2”.', 'Under “Redirects”, press “Add Redirect”, paste the redirect address from here and save the changes.', 'On the same page, copy the “Client ID”. Press “Reset Secret” to see the “Client Secret” and copy it too.', 'Come back here and sign in. Discord decides for each application whether it may read messages.'],
      zh: ['打开下面的页面并登录 Discord。', '按“New Application”，输入名称并创建。', '在菜单里打开“OAuth2”。', '在“Redirects”下按“Add Redirect”，粘贴这里的回调地址并保存。', '在同一页复制“Client ID”。按“Reset Secret”查看“Client Secret”，也复制过来。', '回到这里登录。应用能否读取消息由 Discord 决定。'],
      de: ['Öffne die Seite unten und melde dich bei Discord an.', 'Drücke auf „New Application“, gib einen Namen ein und lege sie an.', 'Öffne im Menü „OAuth2“.', 'Drücke unter „Redirects“ auf „Add Redirect“, füge die Rücksprungadresse von hier ein und speichere.', 'Kopiere auf derselben Seite die „Client ID“. „Reset Secret“ zeigt dir das „Client Secret“, kopiere es ebenfalls.', 'Komm hierher zurück und melde dich an. Ob eine Anwendung Nachrichten lesen darf, entscheidet Discord für jede einzeln.'],
    },
  },
  asana: {
    link: same('https://app.asana.com/0/my-apps'),
    steps: {
      en: ['Open the page below and sign in to Asana.', 'Press “Create new app”, enter a name, choose “MCP app” as the type and create it.', 'Copy the “Client ID” and the “Client secret” into the fields here.', 'In the menu, open “OAuth” and add the redirect address from here.', 'Open “Manage distribution”, choose your workspace or “Any workspace” and save. Without this step Asana refuses the sign-in.', 'Come back here and sign in.'],
      zh: ['打开下面的页面并登录 Asana。', '按“Create new app”，输入名称，类型选“MCP app”，然后创建。', '把“Client ID”和“Client secret”复制到这里。', '在菜单里打开“OAuth”，添加这里的回调地址。', '打开“Manage distribution”，选择你的工作区或“Any workspace”并保存。少了这一步 Asana 会拒绝登录。', '回到这里登录。'],
      de: ['Öffne die Seite unten und melde dich bei Asana an.', 'Drücke auf „Create new app“, gib einen Namen ein, wähle als Art „MCP app“ und lege sie an.', 'Kopiere „Client ID“ und „Client secret“ in die Felder hier.', 'Öffne im Menü „OAuth“ und trage die Rücksprungadresse von hier ein.', 'Öffne „Manage distribution“, wähle deinen Workspace oder „Any workspace“ und speichere. Ohne diesen Schritt lehnt Asana die Anmeldung ab.', 'Komm hierher zurück und melde dich an.'],
    },
  },
  hubspot: {
    link: same('https://app.hubspot.com/'),
    steps: {
      en: ['Open the page below and sign in to HubSpot.', 'In the menu, open “Development”, then “MCP Connectors”.', 'Press “Create MCP connector”, enter a name and paste the redirect address from here.', 'Copy the “Client ID” and the “Client secret” into the fields here.', 'Come back here and sign in.'],
      zh: ['打开下面的页面并登录 HubSpot。', '在菜单里打开“Development”，再打开“MCP Connectors”。', '按“Create MCP connector”，输入名称并粘贴这里的回调地址。', '把“Client ID”和“Client secret”复制到这里。', '回到这里登录。'],
      de: ['Öffne die Seite unten und melde dich bei HubSpot an.', 'Öffne im Menü „Development“ und dort „MCP Connectors“.', 'Drücke auf „Create MCP connector“, gib einen Namen ein und füge die Rücksprungadresse von hier ein.', 'Kopiere „Client ID“ und „Client secret“ in die Felder hier.', 'Komm hierher zurück und melde dich an.'],
    },
  },
  pagerduty: {
    link: same('https://app.pagerduty.com/'),
    steps: {
      en: ['Open the page below and sign in to PagerDuty.', 'In the menu, open “Integrations”, then “App Registration”, and press “New App”.', 'Enter a name and a description, choose “OAuth 2.0” and continue.', 'Paste the redirect address from here and choose the permissions. The ones ending in “.read” are enough for reading.', 'Register the app and copy the “Client ID” and the “Client Secret” into the fields here.', 'Come back here and sign in.'],
      zh: ['打开下面的页面并登录 PagerDuty。', '在菜单里打开“Integrations”，再打开“App Registration”，按“New App”。', '输入名称和说明，选择“OAuth 2.0”并继续。', '粘贴这里的回调地址并选择权限。只读的话，选以“.read”结尾的就够了。', '注册应用，把“Client ID”和“Client Secret”复制到这里。', '回到这里登录。'],
      de: ['Öffne die Seite unten und melde dich bei PagerDuty an.', 'Öffne im Menü „Integrations“ und dort „App Registration“, dann drücke auf „New App“.', 'Gib Namen und Beschreibung ein, wähle „OAuth 2.0“ und geh weiter.', 'Füge die Rücksprungadresse von hier ein und wähle die Rechte. Zum Lesen reichen die, die auf „.read“ enden.', 'Registriere die App und kopiere „Client ID“ und „Client Secret“ in die Felder hier.', 'Komm hierher zurück und melde dich an.'],
    },
  },
  box: {
    link: same('https://app.box.com/master'),
    steps: {
      en: ['Open the page below and sign in to Box as an administrator.', 'In the menu, open “Integrations” and search for “Box MCP server”.', 'Open “Configure”. Under “Additional Configuration”, press “Add Integration Credentials”, enter a name and save.', 'Open the new entry and copy the “Client ID” and the “Client Secret” into the fields here.', 'Enter the redirect address from here there, choose the access scopes and save.', 'Come back here and sign in.'],
      zh: ['打开下面的页面，以管理员身份登录 Box。', '在菜单里打开“Integrations”，搜索“Box MCP server”。', '打开“Configure”，在“Additional Configuration”下按“Add Integration Credentials”，输入名称并保存。', '展开新条目，把“Client ID”和“Client Secret”复制到这里。', '在那里填入这里的回调地址，选择访问范围并保存。', '回到这里登录。'],
      de: ['Öffne die Seite unten und melde dich bei Box als Administrator an.', 'Öffne im Menü „Integrations“ und suche nach „Box MCP server“.', 'Öffne „Configure“. Drücke unter „Additional Configuration“ auf „Add Integration Credentials“, gib einen Namen ein und speichere.', 'Klappe den neuen Eintrag auf und kopiere „Client ID“ und „Client Secret“ in die Felder hier.', 'Trage dort die Rücksprungadresse von hier ein, wähle die Zugriffsrechte und speichere.', 'Komm hierher zurück und melde dich an.'],
    },
  },
} satisfies Record<string, AppSetup>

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
  /** Only these of its tools, where it has more than an agent needs. */
  tools?: string[]
  /** A reading tool to call once after the sign-in, for a vendor that lists its tools to anybody. */
  probe?: { tool: string; args: Record<string, unknown> }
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
    auth: { kind: 'oauth', clientIdRequired: true, clientSecretRequired: true, issuer: 'https://app.asana.com', developer: 'https://app.asana.com/0/my-apps', setup: SETUP.asana },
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
  { id: 'hubspot', name: 'HubSpot', category: 'work', url: 'https://mcp.hubspot.com/', auth: { kind: 'oauth', clientIdRequired: true, clientSecretRequired: true, developer: 'https://app.hubspot.com/', setup: SETUP.hubspot }, docs: 'https://developers.hubspot.com/mcp', icon: 'hubspot', color: '#FF7A59',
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
  { id: 'google-calendar', name: 'Google Calendar', category: 'work', url: 'https://calendarmcp.googleapis.com/mcp/v1',
    auth: { kind: 'oauth', clientIdRequired: true, clientSecretRequired: true, developer: 'https://console.cloud.google.com/auth/clients', provider: GOOGLE, params: GOOGLE_PARAMS, setup: SETUP.google,
      scopes: { read: google('calendar.events.readonly', 'calendar.calendarlist.readonly'), write: google('calendar.events', 'calendar.calendarlist.readonly') } },
    probe: { tool: 'list_calendars', args: {} }, docs: 'https://developers.google.com/workspace/guides/configure-mcp-servers', icon: 'googlecalendar', color: '#4285F4',
    about: { en: 'Events in all your Google calendars: find, create, change and answer them.', zh: '你所有 Google 日历里的日程：查找、创建、修改和回复。', de: 'Termine in allen deinen Google-Kalendern finden, anlegen, ändern und beantworten.' } },
  { id: 'google-contacts', name: 'Google Contacts', category: 'work', url: 'https://people.googleapis.com/mcp/v1',
    auth: { kind: 'oauth', clientIdRequired: true, clientSecretRequired: true, developer: 'https://console.cloud.google.com/auth/clients', provider: GOOGLE, params: GOOGLE_PARAMS, setup: SETUP.google,
      scopes: { read: google('contacts.readonly'), write: google('contacts.readonly') } },
    tools: ['search_contacts'],
    probe: { tool: 'search_contacts', args: { query: 'a' } }, docs: 'https://developers.google.com/people/api/mcp', color: '#4285F4',
    about: { en: 'Look up names, addresses and numbers in your Google contacts. Reading only.', zh: '在你的 Google 通讯录里查找姓名、地址和号码。只能读取。', de: 'Namen, Adressen und Nummern in deinen Google-Kontakten nachschlagen. Nur zum Lesen.' } },

  // ---- talk
  { id: 'gmail', name: 'Gmail', category: 'talk', url: 'https://gmailmcp.googleapis.com/mcp/v1',
    auth: { kind: 'oauth', clientIdRequired: true, clientSecretRequired: true, developer: 'https://console.cloud.google.com/auth/clients', provider: GOOGLE, params: GOOGLE_PARAMS, setup: SETUP.google,
      scopes: { read: google('gmail.readonly'), write: google('gmail.readonly', 'gmail.compose', 'gmail.modify') } },
    tools: ['search_threads', 'get_thread', 'get_message', 'list_drafts', 'get_draft', 'list_labels', 'create_draft', 'update_draft', 'send_message', 'reply', 'forward', 'create_label', 'label_thread', 'unlabel_thread', 'update_message_labels', 'mark_thread_spam', 'unmark_thread_spam', 'trash_thread', 'untrash_thread'],
    probe: { tool: 'list_labels', args: {} }, docs: 'https://developers.google.com/workspace/guides/configure-mcp-servers', icon: 'gmail', color: '#EA4335',
    about: { en: 'Search and read your mail at Google, write drafts and send.', zh: '搜索和阅读你的 Gmail 邮件，写草稿和发送。', de: 'Deine Mails bei Google durchsuchen und lesen, Entwürfe schreiben und senden.' } },
  { id: 'slack', name: 'Slack', category: 'talk', url: 'https://mcp.slack.com/mcp', auth: { kind: 'oauth', clientIdRequired: true, clientSecretRequired: true, developer: 'https://api.slack.com/apps', setup: SETUP.slack, scopes: { read: SLACK_READ, write: SLACK_WRITE } }, docs: 'https://docs.slack.dev/ai/mcp-server/', color: '#4A154B',
    about: { en: 'Search and read channels and messages in your workspace.', zh: '搜索和阅读你工作区里的频道与消息。', de: 'Kanäle und Nachrichten in deinem Workspace durchsuchen und lesen.' } },
  { id: 'discord', name: 'Discord', category: 'talk', url: 'https://mcp.discord.com/mcp', auth: { kind: 'oauth', clientIdRequired: true, developer: 'https://discord.com/developers/applications', setup: SETUP.discord }, docs: 'https://discord.com/developers/docs/intro', icon: 'discord', color: '#5865F2',
    about: { en: 'Your servers and channels.', zh: '你的服务器与频道。', de: 'Deine Server und Kanäle.' } },

  // ---- dev
  { id: 'github', name: 'GitHub', category: 'dev', url: 'https://api.githubcopilot.com/mcp/', auth: { kind: 'oauth', clientIdRequired: true, clientSecretRequired: true, developer: 'https://github.com/settings/apps/new', setup: SETUP.github,
      // a GitHub App carries its own permissions; these are for an OAuth App, whose `repo` always includes writing
      scopes: { read: ['read:org', 'read:user', 'user:email', 'read:packages', 'read:project'], write: ['repo', 'read:org', 'read:user', 'user:email', 'read:packages', 'project', 'gist', 'notifications'] } }, docs: 'https://github.com/github/github-mcp-server', icon: 'github', color: '#181717',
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
  { id: 'render', name: 'Render', category: 'dev', url: 'https://mcp.render.com/mcp', auth: { kind: 'key', header: 'Authorization', prefix: 'Bearer ', where: 'Account Settings → API Keys' }, docs: 'https://render.com/docs/mcp-server', icon: 'render', color: '#46E3B7',
    about: { en: 'Services, deploys, logs and databases on Render.', zh: 'Render 上的服务、部署、日志与数据库。', de: 'Dienste, Deployments, Logs und Datenbanken bei Render.' } },
  { id: 'heroku', name: 'Heroku', category: 'dev', url: 'https://mcp.heroku.com/mcp', auth: { kind: 'key', header: 'Authorization', prefix: 'Bearer ', where: 'Account settings → API Key' }, docs: 'https://devcenter.heroku.com/articles/heroku-mcp-server', color: '#430098',
    about: { en: 'Apps, dynos, add-ons and logs.', zh: '应用、dyno、插件与日志。', de: 'Apps, Dynos, Add-ons und Logs.' } },
  { id: 'digitalocean', name: 'DigitalOcean', category: 'dev', url: 'https://mcp.digitalocean.com/mcp', auth: { kind: 'auto' }, docs: 'https://docs.digitalocean.com/reference/mcp/', icon: 'digitalocean', color: '#0080FF',
    about: { en: 'Droplets, apps and databases.', zh: 'Droplet、应用与数据库。', de: 'Droplets, Apps und Datenbanken.' } },
  { id: 'buildkite', name: 'Buildkite', category: 'dev', url: 'https://mcp.buildkite.com/mcp', auth: { kind: 'oauth' }, docs: 'https://buildkite.com/docs/apis/mcp-server', icon: 'buildkite', color: '#14CC80',
    about: { en: 'Pipelines, builds and test results.', zh: '流水线、构建与测试结果。', de: 'Pipelines, Builds und Testergebnisse.' } },
  { id: 'bitrise', name: 'Bitrise', category: 'dev', url: 'https://mcp.bitrise.io/mcp', auth: { kind: 'key', header: 'Authorization', prefix: 'Bearer ', where: 'Account settings → Security → Personal access tokens' }, docs: 'https://docs.bitrise.io/', icon: 'bitrise', color: '#683D87',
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
  { id: 'pagerduty', name: 'PagerDuty', category: 'dev', url: 'https://mcp.pagerduty.com/mcp', auth: { kind: 'oauth', clientIdRequired: true, clientSecretRequired: true, developer: 'https://app.pagerduty.com/', setup: SETUP.pagerduty }, docs: 'https://support.pagerduty.com/main/docs/pagerduty-mcp-server-integration-guide', icon: 'pagerduty', color: '#06AC38',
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
  { id: 'google-drive', name: 'Google Drive', category: 'files', url: 'https://drivemcp.googleapis.com/mcp/v1',
    auth: { kind: 'oauth', clientIdRequired: true, clientSecretRequired: true, developer: 'https://console.cloud.google.com/auth/clients', provider: GOOGLE, params: GOOGLE_PARAMS, setup: SETUP.google,
      scopes: { read: google('drive.readonly'), write: google('drive.readonly', 'drive.file') } },
    probe: { tool: 'list_recent_files', args: {} }, docs: 'https://developers.google.com/workspace/guides/configure-mcp-servers', icon: 'googledrive', color: '#1FA463',
    about: { en: 'Search and read the files in your Drive. Changes reach only files Puck created there.', zh: '搜索和阅读你云端硬盘里的文件。只能修改 Puck 在那里创建的文件。', de: 'Dateien in deinem Drive durchsuchen und lesen. Ändern kann Puck nur Dateien, die es dort selbst angelegt hat.' } },
  { id: 'dropbox', name: 'Dropbox', category: 'files', url: 'https://mcp.dropbox.com/mcp', auth: { kind: 'oauth' }, docs: 'https://www.dropbox.com/developers', icon: 'dropbox', color: '#0061FF',
    about: { en: 'Search and read the files in your Dropbox.', zh: '搜索和阅读 Dropbox 里的文件。', de: 'Die Dateien in deiner Dropbox durchsuchen und lesen.' } },
  { id: 'box', name: 'Box', category: 'files', url: 'https://mcp.box.com', auth: { kind: 'oauth', clientIdRequired: true, clientSecretRequired: true, developer: 'https://app.box.com/master', setup: SETUP.box }, docs: 'https://developer.box.com/guides/box-mcp/remote/', icon: 'box', color: '#0061D5',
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
  /** How to switch it on there and where the key is made. */
  hint: { en: string; zh: string; de: string }
  /** An address as people type it. */
  example: string
  path?: string
  /** The endpoint of releases that do not know `path` yet. */
  olderPath?: string
  /** Tools that can reach other people or do anything at all: they ask each time, at home too. */
  asks?: string[]
  /** The tools to offer the model, when the server has many more than an assistant needs. */
  tools?: string[]
  npm?: { package: string; version: string; main: string; env: { address: string; key: string; extra?: Record<string, string> }; check: { path: string; header: string; prefix: string } }
}

export const SELF_HOSTED: SelfHostedEntry[] = [
  { id: 'home-assistant', name: 'Home Assistant', path: '/api/mcp/assist', olderPath: '/api/mcp', example: 'http://192.168.1.10:8123', docs: 'https://www.home-assistant.io/integrations/mcp_server/',
    asks: ['homeassistant__call_action'],
    hint: {
      en: 'In Home Assistant, first switch on Settings → System → AI → Model Context Protocol (before version 2026.12: Settings → Devices & services → Add integration → Model Context Protocol Server). Then create the key: your name at the bottom left → Security → Long-lived access tokens. Puck sees the devices you expose to voice assistants.',
      zh: '先在 Home Assistant 中打开“设置 → 系统 → AI → Model Context Protocol”（2026.12 之前的版本：设置 → 设备与服务 → 添加集成 → Model Context Protocol Server）。然后创建密钥：左下角你的名字 → 安全 → 长期访问令牌。Puck 能看到你开放给语音助手的设备。',
      de: 'Schalte in Home Assistant zuerst Einstellungen → System → KI → Model Context Protocol ein (vor Version 2026.12: Einstellungen → Geräte & Dienste → Integration hinzufügen → Model Context Protocol Server). Dann erstelle den Schlüssel: dein Name unten links → Sicherheit → Langlebige Zugriffstoken. Puck sieht die Geräte, die du für Sprachassistenten freigibst.',
    },
    about: { en: 'Your home: read states and switch what you expose to assistants.', zh: '你的家：读取状态，并控制你开放给助手的设备。', de: 'Dein Zuhause: Zustände lesen und schalten, was du für Assistenten freigibst.' } },
  { id: 'opentodo', name: 'OpenTodo', path: '/mcp', example: 'https://todo.example.org', docs: 'https://github.com/OpenTodoApp/OpenTodo/blob/main/docs/mcp.md',
    tools: ['list_workspaces', 'list_projects', 'list_sections', 'list_tasks', 'get_task', 'search_tasks', 'today_summary', 'list_calendar_events', 'find_free_time', 'list_habits', 'list_notes', 'search_notes', 'get_note', 'create_tasks', 'update_tasks', 'complete_tasks', 'reopen_tasks', 'move_tasks', 'schedule_tasks', 'trash_tasks', 'create_project', 'create_sections', 'add_comment', 'add_reminders', 'remove_reminders', 'set_today_focus', 'log_habit', 'create_note', 'append_to_note', 'undo_write'],
    hint: {
      en: 'In OpenTodo: Settings → AI → AI apps. Allow AI apps to connect, then create a token there. With “Read only” Puck can look at tasks; to add and change them, also allow changes and choose a token for that.',
      zh: '在 OpenTodo 中：设置 → AI → AI 应用。先允许 AI 应用连接，再在那里创建令牌。选择“只读”时 Puck 只能查看任务；若要添加和修改，请同时允许更改，并选择相应的令牌。',
      de: 'In OpenTodo: Einstellungen → KI → KI-Apps. Erlaube dort, dass KI-Apps sich verbinden, und erstelle dann ein Token. Mit „Nur lesen“ kann Puck Aufgaben ansehen; zum Anlegen und Ändern erlaube zusätzlich Änderungen und wähle ein Token dafür.',
    },
    about: { en: 'Your tasks and projects; it makes changes only with a token that allows them.', zh: '你的任务与项目；只有令牌允许时才会修改。', de: 'Deine Aufgaben und Projekte; Änderungen macht er nur mit einem Token, das sie erlaubt.' } },
  { id: 'paperless', name: 'Paperless-ngx', example: 'http://192.168.1.10:8000', docs: 'https://github.com/baruchiro/paperless-mcp',
    hint: { en: 'In Paperless: your name at the top right → My Profile → API token.', zh: '在 Paperless 中：右上角你的名字 → 我的个人资料 → API 令牌。', de: 'In Paperless: dein Name oben rechts → Mein Profil → API-Token.' },
    npm: { package: '@baruchiro/paperless-mcp', version: '2.3.1', main: 'build/index.js', env: { address: 'PAPERLESS_URL', key: 'PAPERLESS_API_KEY' }, check: { path: '/api/documents/?page_size=1', header: 'Authorization', prefix: 'Token ' } },
    tools: ['search_documents', 'query_documents', 'get_document', 'get_document_content', 'post_document', 'update_document', 'list_tags', 'create_tag', 'list_correspondents', 'create_correspondent', 'list_document_types', 'create_document_type'],
    about: { en: 'Find, read and file your scanned documents.', zh: '查找、阅读和整理你扫描的文档。', de: 'Deine gescannten Dokumente finden, lesen und ablegen.' } },
  { id: 'audiobookshelf', name: 'Audiobookshelf', example: 'http://192.168.1.10:13378', docs: 'https://github.com/ni-c/audiobookshelf-mcp',
    hint: { en: 'In Audiobookshelf, as an administrator: Settings → API Keys → Add API Key, for your own user (version 2.26 or newer).', zh: '在 Audiobookshelf 中，以管理员身份：设置 → API 密钥 → 添加 API 密钥，并选择你自己的用户（2.26 或更新版本）。', de: 'In Audiobookshelf als Administrator: Einstellungen → API-Schlüssel → API-Schlüssel hinzufügen, für deinen eigenen Benutzer (ab Version 2.26).' },
    npm: { package: 'audiobookshelf-mcp', version: '0.4.0', main: 'dist/index.js', env: { address: 'AUDIOBOOKSHELF_URL', key: 'AUDIOBOOKSHELF_API_KEY', extra: { AUDIOBOOKSHELF_ALLOW_TOOLS: 'essential,list_listening_sessions,get_listening_stats,list_recent_episodes,list_series,get_series,get_podcast_episode' } }, check: { path: '/api/me', header: 'Authorization', prefix: 'Bearer ' } },
    about: { en: 'Your audiobooks and podcasts, and where you stopped listening.', zh: '你的有声书与播客，以及上次听到哪里。', de: 'Deine Hörbücher und Podcasts, und wo du aufgehört hast.' } },
  { id: 'miniflux', name: 'Miniflux', example: 'http://192.168.1.10:8080', docs: 'https://github.com/tan-yong-sheng/miniflux-mcp',
    hint: { en: 'In Miniflux: Settings → API Keys → Create a new API key.', zh: '在 Miniflux 中：设置 → API 密钥 → 创建新的 API 密钥。', de: 'In Miniflux: Einstellungen → API-Schlüssel → Neuen API-Schlüssel erstellen.' },
    npm: { package: 'miniflux-mcp', version: '0.0.12', main: 'dist/server.js', env: { address: 'MINIFLUX_BASE_URL', key: 'MINIFLUX_TOKEN' }, check: { path: '/v1/me', header: 'X-Auth-Token', prefix: '' } },
    about: { en: 'Your feeds and their articles, read only.', zh: '你的订阅源与文章，只读。', de: 'Deine Feeds und ihre Artikel, nur zum Lesen.' } },
  { id: 'emby', name: 'Emby', path: '/mcp', example: 'http://192.168.1.10:8080', docs: 'https://github.com/mattoddie/emby-mcp',
    hint: {
      en: 'Emby needs the companion container emby-mcp. The address is that of the container, not that of Emby, and the key is the MCP_AUTH_TOKEN you gave it. How to start it is on the page “About this connector”.',
      zh: 'Emby 需要配套容器 emby-mcp。地址填写该容器的地址，而不是 Emby 的地址；密钥是你为它设置的 MCP_AUTH_TOKEN。启动方法见“关于此连接器”页面。',
      de: 'Emby braucht den Zusatz-Container emby-mcp. Die Adresse ist die dieses Containers, nicht die von Emby, und der Schlüssel ist das MCP_AUTH_TOKEN, das du ihm gegeben hast. Wie man ihn startet, steht auf der Seite „Über diesen Konnektor“.',
    },
    about: { en: 'Your films and series: what is new, unwatched or playing.', zh: '你的影片与剧集：新增、未看与正在播放。', de: 'Deine Filme und Serien: was neu ist, noch nicht gesehen oder gerade läuft.' } },
]

/**
 * Services without an MCP server of their own that the always-on server speaks to itself
 * (nanomuse/social/). Like the ones above, the desktop and the phones do not list them.
 */
export interface BuiltInEntry {
  id: string
  name: string
  category: Category
  service: 'mastodon' | 'bluesky'
  auth: {
    kind: 'oauth'
    /** The name to type before signing in. */
    account: { label: { en: string; zh: string; de: string }; example: string; required: boolean }
    /** A password made there for one app, in place of the sign-in page. */
    password?: { label: { en: string; zh: string; de: string } }
  }
  hint: { en: string; zh: string; de: string }
  docs: string
  about: { en: string; zh: string; de: string }
}

export const BUILT_IN: BuiltInEntry[] = [
  { id: 'mastodon', name: 'Mastodon', category: 'talk', service: 'mastodon', docs: 'https://joinmastodon.org/',
    auth: { kind: 'oauth', account: { label: { en: 'Your Mastodon server', zh: '你的 Mastodon 服务器', de: 'Dein Mastodon-Server' }, example: 'mastodon.social', required: true } },
    hint: {
      en: 'The name of the server is enough, your whole name such as @name@mastodon.social works too. You then sign in on the page of your own server.',
      zh: '填写服务器名称即可，也可以填写完整的名字，例如 @name@mastodon.social。然后在你自己的服务器页面上登录。',
      de: 'Der Name des Servers reicht, dein ganzer Name wie @name@mastodon.social geht auch. Danach meldest du dich auf der Seite deines eigenen Servers an.',
    },
    about: { en: 'Your timeline, mentions and search; posts, replies and boosts if you allow it.', zh: '你的时间线、提及与搜索；经你允许后也可发帖、回复和转嘟。', de: 'Deine Timeline, Erwähnungen und die Suche; Beiträge, Antworten und Boosts, wenn du es erlaubst.' } },
  { id: 'bluesky', name: 'Bluesky', category: 'talk', service: 'bluesky', docs: 'https://bsky.social/about/support',
    auth: {
      kind: 'oauth',
      account: { label: { en: 'Your name at Bluesky', zh: '你在 Bluesky 的名字', de: 'Dein Name bei Bluesky' }, example: 'name.bsky.social', required: true },
      password: { label: { en: 'App password (optional)', zh: '应用密码（可选）', de: 'App-Passwort (freiwillig)' } },
    },
    hint: {
      en: 'Without an app password you sign in on the page of Bluesky. In the web app this needs a Puck that can be reached from the internet. In the iPhone app it always works, but Bluesky ends it after two weeks. An app password works everywhere and lasts: create it at Bluesky under Settings → Privacy and security → App passwords. It opens the whole account there; that Puck only reads, if you choose so, is then up to Puck alone.',
      zh: '不填应用密码时，你会在 Bluesky 的页面上登录。在网页应用中，这需要你的 Puck 能从互联网访问。在 iPhone 应用中总是可行，但 Bluesky 会在两周后结束登录。应用密码在任何地方都有效且不会过期：在 Bluesky 的“设置 → 隐私和安全 → 应用密码”中创建。它能打开整个账户；如果你选择只读，则只由 Puck 自己遵守。',
      de: 'Ohne App-Passwort meldest du dich auf der Seite von Bluesky an. In der Web-App braucht das einen Puck, der aus dem Internet erreichbar ist. In der iPhone-App geht es immer, aber Bluesky beendet die Anmeldung nach zwei Wochen. Ein App-Passwort geht überall und bleibt gültig: Du erstellst es bei Bluesky unter Einstellungen → Privatsphäre und Sicherheit → App-Passwörter. Es öffnet dort das ganze Konto; dass Puck nur liest, wenn du das wählst, hält dann allein Puck ein.',
    },
    about: { en: 'Your timeline, notifications and search; posts, replies and likes if you allow it.', zh: '你的时间线、通知与搜索；经你允许后也可发帖、回复和点赞。', de: 'Deine Timeline, Mitteilungen und die Suche; Beiträge, Antworten und Likes, wenn du es erlaubst.' } },
]

export const CATEGORY_ORDER: Category[] = ['work', 'talk', 'files', 'dev', 'data', 'design', 'money', 'search', 'misc']

export function catalogueEntry(id: string, savedUrl?: string): CatalogueEntry | undefined {
  const entry = CATALOGUE.find((e) => e.id === id)
  // A user-edited endpoint is not a target for the replacement service's credentials.
  if (entry?.retiredUrl && savedUrl !== undefined && savedUrl !== entry.retiredUrl && savedUrl !== entry.url) return undefined
  return entry
}
