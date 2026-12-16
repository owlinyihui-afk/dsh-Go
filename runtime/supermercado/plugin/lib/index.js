// 超市卡片：把 /sdcard/超市/卡片_*.jpg 收进插件资源，从面板里浏览。
// 每张单的原单照片放在 /sdcard/超市/原单/<单号>.jpg（多张用 _1、_2…），显示在卡片下方对照。
import fs from 'node:fs'
import path from 'node:path'
import crypto from 'node:crypto'
import os from 'node:os'
import { spawn, spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

export const name = 'local-super-cards'

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const CARDS_DIR = process.env.DSH_SUPER_CARDS_DIR || '/sdcard/超市'
const ORIG_DIR = process.env.DSH_SUPER_ORIG_DIR || path.join(CARDS_DIR, '原单')
const STORE = path.join(ROOT, 'assets', 'cards')
const ORIG_STORE = path.join(ROOT, 'assets', 'orig')
const MANIFEST = process.env.DSH_SUPER_CARDS_MANIFEST || path.join(CARDS_DIR, 'cards.manifest.json')
const LINKS_FILE = path.join(CARDS_DIR, '原单对应.json')
const RECORDS_DIR = process.env.DSH_SUPER_RECORDS || '/root/.dsh/skills/supermercado-baodian/单据'
const SCRIPTS_DIR = process.env.DSH_SUPER_SCRIPTS || '/root/.dsh/skills/supermercado-baodian/scripts'
const GOODS_STORE = path.join(ROOT, 'assets', 'goods')
const REPORT_DIR = path.join(CARDS_DIR, '报单')
const PY = process.env.SUPER_PYTHON || 'python3'
const NO_IMG = 'asset:ui/noimg.jpg'
const POLL_MS = 4000
const CHUNK = 24 // 图库每个最多 24 张，超过就分批

const state = {
  cards: [],
  originals: new Map(),
  filter: 'all', // all | today | yesterday | week | month | date
  date: '', // 指定日期 YYYY-MM-DD
  page: 0, // 分批的页码（从 0 起）
  focus: '', // 正在查看某张单的原单时，存它的单号
  focusPage: 1, // 正在查看的是这张单的第几页卡片
  goods: false, // 单据商品图网格
  good: 0, // 正在看第几行商品（1 起，0 表示没选）
  goodsPage: 0, // 商品网格第几页
  goodsPages: 1,
  goodsPageRows: [], // 当前页商品，视图用
  reportJob: '', // 当前报单作业目录
  reportBusy: false, // OCR 还没出结果
  reportCache: null, // 当前报单结果
  reportAt: 0, // 这次识别开始的时间
  reportJobs: [], // 多选时报单作业队列：每张照片一个作业
  imgPickTarget: null, // 行内相册换图：记住要换的是哪张单哪一行
  expanded: false, // “全部”里点了“显示更多”后不再折叠
}

let cardsSigSeen = ''
let batchTimer = null

const FILTERS = [
  { value: 'all', zh: '全部', en: 'All' },
  { value: 'today', zh: '今天', en: 'Today' },
  { value: 'yesterday', zh: '昨天', en: 'Yesterday' },
  { value: 'week', zh: '本周', en: 'This week' },
  { value: 'month', zh: '本月', en: 'This month' },
]

function dayStart(offset) {
  const now = new Date()
  // 营业日从早上 9 点开始：9 点前还算前一天
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 9, 0, 0, 0)
  if (now.getTime() < start.getTime()) start.setDate(start.getDate() - 1)
  start.setDate(start.getDate() - offset)
  return start.getTime()
}

// 时间范围：一天从早上 9 点起算。
function rangeOf(filter) {
  switch (filter) {
    case 'today':
      return [dayStart(0), dayStart(-1)]
    case 'yesterday':
      return [dayStart(1), dayStart(0)]
    case 'week': {
      const bd = new Date(dayStart(0))
      const mondayOffset = (bd.getDay() + 6) % 7
      return [dayStart(mondayOffset), Infinity]
    }
    case 'month': {
      const bd = new Date(dayStart(0))
      return [new Date(bd.getFullYear(), bd.getMonth(), 1, 9).getTime(), Infinity]
    }
    case 'date': {
      const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(state.date || '')
      if (!m) return [-Infinity, Infinity]
      const from = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]), 9).getTime()
      const to = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]) + 1, 9).getTime()
      return [from, to]
    }
    default:
      return [-Infinity, Infinity]
  }
}

function dateText(value) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value || '')
  if (!m) return ''
  const y = Number(m[1])
  const mo = Number(m[2])
  const d = Number(m[3])
  const dt = new Date(y, mo - 1, d)
  if (dt.getFullYear() !== y || dt.getMonth() !== mo - 1 || dt.getDate() !== d) return ''
  return `${m[1]}-${m[2]}-${m[3]}`
}

function filterLabel(filter, en) {
  if (filter === 'date' && dateText(state.date)) return en ? state.date : state.date
  const f = FILTERS.find((x) => x.value === filter) || FILTERS[0]
  return en ? f.en : f.zh
}

// 卡片生成/发布时写下的清单；文件不存在时回退到目录扫描。
function loadManifest() {
  try {
    const data = JSON.parse(fs.readFileSync(MANIFEST, 'utf8'))
    const map = new Map()
    if (data && Array.isArray(data.cards)) {
      for (const c of data.cards) if (c && typeof c.file === 'string') map.set(c.file, c)
    }
    return map
  } catch {
    return new Map()
  }
}

function manifestStamp() {
  try {
    const st = fs.statSync(MANIFEST)
    return `${st.size}|${Math.round(st.mtimeMs)}`
  } catch {
    return ''
  }
}

function isCard(name) {
  return /^卡片_.+\.(jpe?g)$/i.test(name)
}

function isImage(name) {
  return /\.(jpe?g|png)$/i.test(name)
}

function timeText(ms) {
  try {
    const d = new Date(ms)
    const p = (n) => String(n).padStart(2, '0')
    return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
  } catch {
    return ''
  }
}

function captionOf(group, page, total, paged, mtime) {
  const head = paged ? `${group} · ${page}/${total}` : group
  const t = timeText(mtime)
  return `${t ? `${head} · ${t}` : head}`.slice(0, 40)
}

function scan() {
  let names = []
  try {
    names = fs.readdirSync(CARDS_DIR).filter(isCard)
  } catch {
    return []
  }
  const parsed = names.map((file) => {
    const base = file.replace(/^卡片_/, '').replace(/\.[^.]+$/, '')
    const m = /^(.*?)(?:_p(\d+))?$/.exec(base)
    const group = m[1] || base
    const paged = Boolean(m[2])
    const page = paged ? Number(m[2]) : 1
    let mtime = 0
    let size = 0
    try {
      const st = fs.statSync(path.join(CARDS_DIR, file))
      mtime = st.mtimeMs
      size = st.size
    } catch {}
    return { file, name: base, group, page, paged, mtime, size }
  })

  const groups = new Map()
  for (const c of parsed) {
    if (!groups.has(c.group)) groups.set(c.group, { group: c.group, items: [] })
    groups.get(c.group).items.push(c)
  }

  const all = []
  for (const g of groups.values()) {
    g.items.sort((a, b) => a.page - b.page || a.file.localeCompare(b.file))
    const total = g.items.length
    const paged = g.items.some((c) => c.paged) || total > 1
    for (const c of g.items) {
      c.total = total
      c.caption = captionOf(g.group, c.page, total, paged, c.mtime)
      all.push(c)
    }
  }
  const manifest = loadManifest()
  for (const c of all) {
    const m = manifest.get(c.file)
    if (!m) continue
    if (typeof m.businessDate === 'string') c.businessDate = m.businessDate
    if (Array.isArray(m.originals)) c.manifestOriginals = m.originals.map((x) => path.basename(String(x)))
  }
  return all
}

function sortCards(cards, mode) {
  if (mode === 'group') {
    return [...cards].sort(
      (a, b) =>
        a.group.localeCompare(b.group, undefined, { numeric: true }) ||
        a.page - b.page ||
        a.file.localeCompare(b.file),
    )
  }
  // 按时间：以每张单最新一页的修改时间新→旧排；同一单的多页仍按 1、2、3 页顺着排。
  const newest = new Map()
  for (const c of cards) newest.set(c.group, Math.max(newest.get(c.group) || 0, c.mtime))
  return [...cards].sort(
    (a, b) =>
      newest.get(b.group) - newest.get(a.group) ||
      a.group.localeCompare(b.group, undefined, { numeric: true }) ||
      a.page - b.page,
  )
}

function syncAssets(cards) {
  fs.mkdirSync(STORE, { recursive: true })
  const keep = new Set()
  for (const c of cards) {
    const tag = crypto
      .createHash('sha1')
      .update(`${c.file}|${c.size}|${Math.round(c.mtime)}`)
      .digest('hex')
      .slice(0, 12)
    const asset = `c_${tag}.jpg`
    keep.add(asset)
    c.asset = asset
    const dest = path.join(STORE, asset)
    if (!fs.existsSync(dest)) {
      const tmp = path.join(STORE, `${asset}.${process.pid}.tmp`)
      try {
        fs.copyFileSync(path.join(CARDS_DIR, c.file), tmp)
        fs.renameSync(tmp, dest)
      } catch {
        try { fs.rmSync(tmp, { force: true }) } catch {}
        c.asset = ''
      }
    }
  }
  for (const f of fs.readdirSync(STORE)) {
    if (!keep.has(f)) {
      try { fs.rmSync(path.join(STORE, f), { force: true }) } catch {}
    }
  }
}

// 原单照片：/sdcard/超市/原单/<单号>.jpg 或 <单号>_1.jpg、<单号>_2.jpg……
function scanOriginals(cards) {
  const groupSet = new Set(cards.map((c) => c.group))
  for (const r of scanRecords()) groupSet.add(r.group)
  const groups = [...groupSet]
  const map = new Map()
  let names = []
  try {
    names = fs.readdirSync(ORIG_DIR).filter(isImage)
  } catch {
    return map
  }
  for (const g of groups) {
    const hits = []
    for (const name of names) {
      const base = name.replace(/\.[^.]+$/, '')
      let idx = null
      if (base === g) idx = 0
      else if (base.startsWith(`${g}_`)) {
        const rest = base.slice(g.length + 1)
        if (/^\d+$/.test(rest)) idx = Number(rest)
      }
      if (idx !== null) {
        let mtime = 0
        let size = 0
        try {
          const st = fs.statSync(path.join(ORIG_DIR, name))
          mtime = st.mtimeMs
          size = st.size
        } catch {}
        hits.push({ file: path.join(ORIG_DIR, name), idx, size, mtime })
      }
    }
    if (hits.length > 0) {
      hits.sort((a, b) => a.idx - b.idx)
      map.set(g, hits)
    }
  }
  return map
}

function syncOriginals(origMap) {
  fs.mkdirSync(ORIG_STORE, { recursive: true })
  const keep = new Set()
  for (const list of origMap.values()) {
    for (const o of list) {
      const tag = crypto
        .createHash('sha1')
        .update(`${path.basename(o.file)}|${o.size}|${Math.round(o.mtime)}`)
        .digest('hex')
        .slice(0, 12)
      o.asset = `o_${tag}.jpg`
      keep.add(o.asset)
      const dest = path.join(ORIG_STORE, o.asset)
      if (!fs.existsSync(dest)) {
        const tmp = path.join(ORIG_STORE, `${o.asset}.${process.pid}.tmp`)
        try {
          fs.copyFileSync(o.file, tmp)
          fs.renameSync(tmp, dest)
        } catch {
          try { fs.rmSync(tmp, { force: true }) } catch {}
          o.asset = ''
        }
      }
    }
  }
  for (const f of fs.readdirSync(ORIG_STORE)) {
    if (!keep.has(f)) {
      try { fs.rmSync(path.join(ORIG_STORE, f), { force: true }) } catch {}
    }
  }
}

function itemOf(c) {
  return { src: `asset:cards/${c.asset}`, caption: c.caption }
}

// 单据记录：技能的 单据/<单号>.json，里面有商品行、西语全名和 img_dir。
function recordFile(group) {
  // 单号可能带中文（例如 PEX1212-6单），只挡路径分隔符和上级目录。
  const g = String(group || '')
  if (!g || /[\\/]/.test(g) || g.includes('..')) return ''
  return path.join(RECORDS_DIR, `${g}.json`)
}

function loadRecord(group) {
  const file = recordFile(group)
  if (!file) return null
  try {
    const rec = JSON.parse(fs.readFileSync(file, 'utf8'))
    return rec && Array.isArray(rec.items) ? rec : null
  } catch {
    return null
  }
}

function scanRecords() {
  let names = []
  try {
    names = fs.readdirSync(RECORDS_DIR).filter((n) => n.endsWith('.json') && !n.includes('_factura') && !n.includes('_ocr'))
  } catch {
    return []
  }
  const out = []
  for (const n of names) {
    try {
      const p = path.join(RECORDS_DIR, n)
      const st = fs.statSync(p)
      const rec = JSON.parse(fs.readFileSync(p, 'utf8'))
      if (!rec || !Array.isArray(rec.items)) continue
      out.push({ group: n.replace(/\.json$/, ''), rec, mtime: st.mtimeMs })
    } catch {}
  }
  return out
}

function recordTime(rec, mtime) {
  // 单据按“发给核价/落档的时间”归类，不用票面 fecha
  const raw = rec?.report_at ?? rec?.report_time ?? rec?.received_at ?? ''
  if (raw) {
    const t = Date.parse(String(raw))
    if (Number.isFinite(t)) return t
  }
  return mtime
}

// 把当前单据的商品图缩成插件可显示的缩略图（面板的 image 只认 asset: 或小 base64）。
function syncGoods(group, rec) {
  const imgDir = rec.img_dir || '/sdcard/超市/图片'
  fs.mkdirSync(GOODS_STORE, { recursive: true })
  const keep = new Set()
  const rows = (rec.items || []).map((it, i) => {
    const idx = i + 1
    const img = it.img || ''
    let src = NO_IMG
    if (img) {
      try {
        const p = path.join(imgDir, img)
        const st = fs.statSync(p)
        const tag = crypto
          .createHash('sha1')
          .update(`${group}|${idx}|${img}|${st.size}|${Math.round(st.mtimeMs)}`)
          .digest('hex')
          .slice(0, 12)
        const asset = `g_${tag}.jpg`
        keep.add(asset)
        const dest = path.join(GOODS_STORE, asset)
        if (!fs.existsSync(dest)) {
          const tmp = path.join(GOODS_STORE, `${asset}.${process.pid}.tmp`)
          try {
            fs.copyFileSync(p, tmp)
            fs.renameSync(tmp, dest)
          } catch {
            try { fs.rmSync(tmp, { force: true }) } catch {}
          }
        }
        if (fs.existsSync(dest)) src = `asset:goods/${asset}`
      } catch {}
    }
    return {
      i: idx,
      src,
      code: String(it.code || ''),
      cn: String(it.cn || ''),
      es: String(it.es || ''),
      spec: String(it.spec || ''),
      unit: String(it.unit || ''),
      qty: it.qty == null ? '' : String(it.qty),
      cost: it.cost == null ? '' : String(it.cost),
      tax: it.iva == null ? '' : String(it.iva),
      profit: it.margen == null ? '' : String(it.margen),
      price: it.price == null ? '' : String(it.price),
      source: it.img_source || (img ? 'auto' : ''),
    }
  })
  for (const f of fs.readdirSync(GOODS_STORE)) {
    if (!keep.has(f)) {
      try { fs.rmSync(path.join(GOODS_STORE, f), { force: true }) } catch {}
    }
  }
  return rows
}

function goodsSignature(group) {
  const file = recordFile(group)
  if (!file) return ''
  try {
    const st = fs.statSync(file)
    const rec = JSON.parse(fs.readFileSync(file, 'utf8'))
    const imgDir = rec.img_dir || ''
    const imgs = (rec.items || [])
      .map((it) => {
        if (!it.img) return ''
        try {
          const s = fs.statSync(path.join(imgDir, it.img))
          return `${it.img}:${s.size}:${Math.round(s.mtimeMs)}`
        } catch {
          return `${it.img}:missing`
        }
      })
      .join(',')
    return `${st.size}|${Math.round(st.mtimeMs)}|${imgs}`
  } catch {
    return ''
  }
}

function runBg(args) {
  try {
    const child = spawn(PY, args, { detached: true, stdio: 'ignore' })
    child.on('error', () => {})
    child.unref()
  } catch {}
}

function autoImgBg(rec, extra = []) {
  runBg([path.join(SCRIPTS_DIR, 'autoimg.py'), rec, ...extra])
}

function rebuildCardsBg(rec) {
  runBg([path.join(SCRIPTS_DIR, 'rebuild_cards.py'), rec, CARDS_DIR])
}

function goodsDetail(rows, idx) {
  const row = rows[idx - 1]
  if (!row) return null
  const srcLabel = row.source === 'manual' ? '手动换图' : row.source === 'auto' ? '自动找图' : '还没有图'
  const n = (v) => (Number.isFinite(Number(v)) ? Number(v) : 0)
  return {
    ...row,
    count: rows.length,
    srcLabel,
    title: `第 ${row.i}/${rows.length} 项`,
    edit: {
      qty: n(row.qty), cost: n(row.cost), tax: n(row.tax), profit: n(row.profit), price: n(row.price),
    },
    kv: [
      ['西语原名', row.es || '—'],
      ['规格', row.spec || '—'],
      ['条码', row.code || '—'],
      ['图源', srcLabel],
    ],
  }
}

function reportResult(jobDir) {
  try {
    return JSON.parse(fs.readFileSync(path.join(jobDir, 'result.json'), 'utf8'))
  } catch {
    return null
  }
}

function safeReportDir(dir) {
  try {
    const base = path.resolve(REPORT_DIR)
    const p = path.resolve(String(dir || ''))
    return p.startsWith(base + path.sep) ? p : ''
  } catch {
    return ''
  }
}

const REPORT_JOB_TIMEOUT = 90000 // 单张照片识别超时

// 起一张照片的本机识别；detached + unref，结果看作业目录里的 result.json。
function startOcrJob(photo, jobDir, onError) {
  let child
  try {
    child = spawn(
      PY,
      [path.join(SCRIPTS_DIR, 'baodian_ocr.py'), photo, '--out', jobDir, '--cards', CARDS_DIR],
      { detached: true, stdio: 'ignore' },
    )
  } catch {
    if (onError) onError()
    return null
  }
  child.on('error', () => { if (onError) onError() })
  child.unref()
  return child
}

function batchItemStatus(it) {
  const r = reportResult(it.dir)
  if (r) return { r }
  if (it.error) return { error: it.error }
  if (it.startedAt && Date.now() - it.startedAt > REPORT_JOB_TIMEOUT) return { error: '识别超时' }
  return { pending: true, started: Boolean(it.startedAt) }
}

function batchDone(it) {
  return Boolean(reportResult(it.dir) || it.error || (it.startedAt && Date.now() - it.startedAt > REPORT_JOB_TIMEOUT))
}

// 多选时一次只跑一张，跑完再起下一张，免得手机同时跑几份 OCR。
function pumpBatch() {
  const jobs = state.reportJobs
  if (!jobs.length) {
    stopBatchTimer()
    return
  }
  for (const it of jobs) {
    if (!it.error && it.startedAt && !reportResult(it.dir) && Date.now() - it.startedAt > REPORT_JOB_TIMEOUT) {
      if (it.pid) {
        try { process.kill(it.pid, 'SIGTERM') } catch {}
      }
      it.error = '识别超时'
    }
  }
  const running = jobs.some((it) => it.startedAt && !batchDone(it))
  if (!running) {
    const next = jobs.find((it) => !it.startedAt && !batchDone(it))
    if (next) {
      next.startedAt = Date.now()
      next.error = ''
      const child = startOcrJob(next.photo, next.dir, () => { next.error = '本机识别程序没有启动' })
      next.pid = child ? child.pid || 0 : 0
    }
  }
  if (jobs.every(batchDone)) {
    state.reportBusy = false
    stopBatchTimer()
  }
}

function stopBatchTimer() {
  if (batchTimer) {
    clearInterval(batchTimer)
    batchTimer = null
  }
}

function ensureBatchTimer() {
  if (batchTimer) return
  batchTimer = setInterval(() => {
    try { pumpBatch() } catch {}
  }, 1500)
  if (batchTimer.unref) batchTimer.unref()
}

// 放弃这一批：把还在跑的识别停掉，清空队列。
function cancelBatch() {
  for (const it of state.reportJobs) {
    if (it.pid && !reportResult(it.dir)) {
      try { process.kill(it.pid, 'SIGTERM') } catch {}
    }
  }
  stopBatchTimer()
  state.reportJobs = []
}

function recentReports() {
  let names = []
  try {
    names = fs.readdirSync(REPORT_DIR).filter((n) => fs.statSync(path.join(REPORT_DIR, n)).isDirectory())
  } catch {
    return []
  }
  const out = []
  for (const n of names) {
    const dir = path.join(REPORT_DIR, n)
    const r = reportResult(dir)
    if (!r) continue
    let at = 0
    try { at = fs.statSync(path.join(dir, 'result.json')).mtimeMs } catch {}
    out.push({ dir, r, at })
  }
  out.sort((a, b) => b.at - a.at)
  return out.slice(0, 6)
}

function moneyText(v) {
  const n = Number(v)
  if (!Number.isFinite(n)) return '—'
  try {
    return new Intl.NumberFormat('es-AR', { maximumFractionDigits: 2 }).format(n)
  } catch {
    return String(n)
  }
}

function reportDateText(ms) {
  try {
    const d = new Date(ms)
    const p = (n) => String(n).padStart(2, '0')
    return `${p(d.getDate())}/${p(d.getMonth() + 1)}/${d.getFullYear()}`
  } catch {
    return ''
  }
}

function fmtNum(v, digits = 2) {
  const n = Number(v)
  if (!Number.isFinite(n)) return '—'
  return String(Number(n.toFixed(digits)))
}

function inputValue(event) {
  const raw = event?.value
  if (raw && typeof raw === 'object') {
    if (raw.value !== undefined) return raw.value
    if (raw.v !== undefined) return raw.v
  }
  return raw
}

function applyEdit(field, event) {
  const v = inputValue(event)
  const n = Number(String(v ?? '').replace(',', '.'))
  if (!Number.isFinite(n)) return { toast: '请填数字' }
  const recPath = recordFile(state.focus)
  if (!recPath || !state.good) return { toast: '先选商品' }
  const r = spawnSync(
    PY,
    [path.join(SCRIPTS_DIR, 'edit_item.py'), recPath, '--index', String(state.good), '--field', field, '--value', String(n)],
    { encoding: 'utf8', timeout: 4500 },
  )
  if (r.status !== 0) return { toast: '这个数字没有改成' }
  const cards = loadCards()
  return [
    { type: 'patch', id: 'cards', data: fullData(cards) },
    { type: 'refresh', id: 'cards' },
  ]
}

function buildReportPayload() {
  if (!state.reportJobs.length && state.reportBusy && state.reportAt && Date.now() - state.reportAt > REPORT_JOB_TIMEOUT) {
    state.reportBusy = false
    state.reportCache = { ok: false, error: '识别超过 90 秒还没有结果，请换一张再试' }
  }
  if (state.reportJob && !state.reportCache) {
    const r = reportResult(state.reportJob)
    if (r) {
      state.reportCache = r
      state.reportBusy = false
    }
  }
  const r = state.reportCache
  let cards = []
  if (r && r.ok && r.numero) {
    const all = ensureCardsFresh()
    cards = all
      .filter((c) => c.group === r.numero && c.asset)
      .map((c) => ({ src: `asset:cards/${c.asset}`, caption: c.caption }))
  }
  const recent = recentReports().map((x) => ({
    title: `${x.r.numero || '识别失败'} · ${x.r.supplier || ''}`.trim().slice(0, 40) || '报单',
    subtitle: x.r.ok
      ? `${x.r.fecha || ''} · ${x.r.items_count || 0} 行 · $${moneyText(x.r.total)} · ${x.r.status || '待确认'}`
      : '识别失败，点开看原因',
    action: { id: 'openJob', args: { dir: x.dir } },
  }))
  const probs = (r && (r.problems || r.issues || [])) || []
  const rec = r && r.ok && r.numero ? loadRecord(r.numero) : null
  const itemList = ((rec && rec.items) || []).slice(0, 48).map((it, idx) => ({
    title: `${idx + 1}. ${it.cn || it.es || '未命名'}`.slice(0, 40),
    subtitle: `进 ${moneyText(it.cost)} · 税 ${it.iva == null ? '—' : fmtNum(it.iva)}% · 利 ${it.margen == null ? '—' : fmtNum(it.margen)}%`.slice(0, 60),
    trailing: `建议 $${moneyText(it.price)}`,
    action: { id: 'openItem', args: { group: r.numero, i: idx + 1 } },
  }))
  let headline = ''
  if (r) {
    if (!r.ok) headline = '识别没有成功'
    else if (r.duplicate) headline = '这张单已经存在，没有覆盖原记录'
    else if (r.can_render) headline = '对账通过，已生成待确认草稿'
    else headline = `识别完成，有 ${probs.length || '几'} 处需要核对`
  }
  const batchJobs = state.reportJobs
  const batchDoneCount = batchJobs.filter((it) => { const b = reportResult(it.dir); return Boolean(b && b.ok) }).length
  const batchFinished = batchJobs.length > 0 && batchJobs.every(batchDone)
  const batchItems = batchJobs.map((it, idx) => {
    const st = batchItemStatus(it)
    if (st.r) {
      const rr = st.r
      const title = rr.ok
        ? `第 ${idx + 1} 张 · ${String(rr.numero || '已识别')}${rr.supplier ? ' · ' + String(rr.supplier) : ''}`
        : `第 ${idx + 1} 张 · 识别没有成功`
      const subtitle = rr.ok
        ? `${rr.fecha || ''} · ${rr.items_count || 0} 行 · $${moneyText(rr.total)} · ${rr.duplicate ? '已存在，未覆盖' : rr.status || '待确认'}`
        : String(rr.error || '识别没有成功')
      return {
        title: title.slice(0, 40),
        subtitle: subtitle.slice(0, 60),
        action: { id: 'openJob', args: { dir: it.dir } },
      }
    }
    if (st.error) {
      return {
        title: `第 ${idx + 1} 张 · ${st.error}`.slice(0, 40),
        subtitle: '点一下重新识别这张',
        action: { id: 'retryJob', args: { dir: it.dir } },
      }
    }
    return {
      title: `第 ${idx + 1} 张 · ${st.started ? '识别中' : '排队中'}`,
      subtitle: it.name ? String(it.name).slice(0, 60) : '',
    }
  })
  const batchFailed = batchJobs.length - batchDoneCount
  let batchHeadline = ''
  if (batchJobs.length) {
    batchHeadline = batchFinished
      ? (batchFailed ? `识别完成：${batchDoneCount} 张有结果，${batchFailed} 张没成功，点一下重试` : `识别完成：${batchJobs.length} 张，点开一张核对`)
      : `正在识别：已有 ${batchDoneCount}/${batchJobs.length} 张出结果`
  }
  return {
    busy: Boolean(state.reportBusy),
    hasReport: Boolean(r),
    reportOk: Boolean(r && r.ok),
    error: r && !r.ok ? String(r.error || '识别没有成功') : '',
    numero: r ? String(r.numero || '') : '',
    supplier: r ? String(r.supplier || '') : '',
    fecha: r ? String(r.fecha || '') : '',
    tipo: r ? String(r.tipo_doc || '') : '',
    status: r ? String(r.status || '待确认') : '',
    duplicate: Boolean(r && r.duplicate),
    balanced: Boolean(r && r.can_render),
    itemsCount: r ? String(r.items_count || 0) : '0',
    total: r ? `$${moneyText(r.total)}` : '—',
    venta: r ? `$${moneyText(r.venta)}` : '—',
    cards,
    kv: r && r.ok
      ? [
          ['供应商', String(r.supplier || '—').slice(0, 60)],
          ['日期', String(r.fecha || '—')],
          ['类型', String(r.tipo_doc || '—')],
          ['状态', r.duplicate ? '已存在，未覆盖' : String(r.status || '待确认')],
          ['单号', String(r.numero || '—')],
          ['商品行', `${r.items_count || 0} 行`],
        ]
      : [],
    problems: probs.slice(0, 8).map((p) => {
      const text = String(p)
      const i = text.indexOf('：')
      return i > 0
        ? { title: text.slice(0, i).slice(0, 30), subtitle: text.slice(i + 1).slice(0, 60), tone: 'warn' }
        : { title: text.slice(0, 50), tone: 'warn' }
    }),
    problemNote: probs.length
      ? `待核对 ${probs.length} 项（显示前 ${Math.min(8, probs.length)} 项）`
      : '没有发现阻断项',
    headline,
    tone: !r ? 'info' : !r.ok ? 'bad' : r.duplicate ? 'info' : r.can_render ? 'good' : 'warn',
    items: itemList,
    itemsNote: itemList.length ? `共 ${itemList.length} 项 · 点一项直接去改价和换图` : '',
    recent,
    batchTotal: batchJobs.length,
    batchHeadline,
    batchTone: batchFinished ? (batchFailed ? 'warn' : 'good') : 'info',
    batchItems,
  }
}

// 可选的手工对应表（插件根目录 links.json）：单号 → 每一页卡片对应的原单文件名。
function loadLinkMap() {
  for (const file of [LINKS_FILE, path.join(ROOT, 'links.json')]) {
    try {
      const data = JSON.parse(fs.readFileSync(file, 'utf8'))
      if (data && typeof data === 'object' && !Array.isArray(data)) return data
    } catch {}
  }
  return {}
}

// 这一页卡片自己的原单：先看手工对应表；没有时按页序分配本组原单。
function originalsForCard(c, cards, origMap) {
  const all = (origMap.get(c.group) || []).filter((o) => o.asset)
  if (all.length === 0) return []

  const card = cards.find((x) => x.group === c.group && x.page === c.page) || c
  if (Array.isArray(card.manifestOriginals)) {
    const want = new Set(card.manifestOriginals)
    return all.filter((o) => want.has(path.basename(o.file)))
  }

  const links = loadLinkMap()[c.group]
  if (Array.isArray(links)) {
    const names = links[c.page - 1]
    if (Array.isArray(names) && names.length > 0) {
      const want = new Set(names.map((n) => path.basename(String(n))))
      const picked = all.filter((o) => want.has(path.basename(o.file)))
      if (picked.length > 0) return picked
    }
  }

  let totalPages = c.page
  for (const x of cards) if (x.group === c.group) totalPages = Math.max(totalPages, x.page)
  const i = Math.max(0, Math.min(c.page - 1, totalPages - 1))
  const n = all.length
  if (n <= totalPages) return [all[Math.min(n - 1, Math.floor((i * n) / totalPages))]]
  const start = Math.floor((i * n) / totalPages)
  const end = Math.max(start + 1, Math.floor(((i + 1) * n) / totalPages))
  return all.slice(start, end)
}

// 有对应原单的卡片：标题前加链接标志，点按跳到这一页卡片自己的原单。
function cardItemOf(c, cards, origMap) {
  const item = itemOf(c)
  const n = originalsForCard(c, cards, origMap).length
  if (!n) return item
  return {
    src: item.src,
    caption: `🔗${n > 1 ? `×${n}` : ''} ${item.caption}`.slice(0, 40),
    action: { id: 'openOrig', args: { group: c.group, page: c.page } },
  }
}

function origItemOf(o, group, index, total) {
  return {
    src: `asset:orig/${o.asset}`,
    caption: total > 1 ? `${group} · 原单 ${index + 1}/${total}` : `${group} · 原单`,
  }
}

function originalsFor(origMap, cards) {
  const groups = []
  for (const c of cards) if (!groups.includes(c.group)) groups.push(c.group)
  const items = []
  for (const g of groups) {
    const list = (origMap.get(g) || []).filter((o) => o.asset)
    list.forEach((o, i) => items.push(origItemOf(o, g, i, list.length)))
  }
  return items
}

function countOriginals(origMap, cards) {
  const groups = new Set(cards.map((c) => c.group))
  let n = 0
  for (const g of groups) n += (origMap.get(g) || []).length
  return n
}

function filteredSorted(cards, filter) {
  const [from, to] = rangeOf(filter)
  // 以每张单最新一页的时间判断整张单属于哪个时间段，避免同一张单的多页被拆开。
  const newest = new Map()
  for (const c of cards) newest.set(c.group, Math.max(newest.get(c.group) || 0, c.mtime))
  const keep = new Set()
  for (const c of cards) {
    const t = newest.get(c.group) || 0
    if (t >= from && t < to) keep.add(c.group)
  }
  return sortCards(cards.filter((c) => keep.has(c.group)), 'time')
}

function pagesOf(origMap, list) {
  return Math.max(
    1,
    Math.ceil(list.length / CHUNK),
    Math.ceil(countOriginals(origMap, list) / CHUNK),
  )
}

// 当前选择（时间范围 + 排序 + 分批）这一份数据：只有一份，保证不超 32 KiB。
function buildModernData(cards) {
  const list = filteredSorted(cards, state.filter)
  const cardItems = list.filter((c) => c.asset).map((c) => cardItemOf(c, cards, state.originals))
  const collapsed = !state.expanded
  let cardData = cardItems
  if (collapsed) {
    cardData = cardItems.slice(0, 5)
    if (cardItems.length > 5) {
      cardData.push({
        src: 'asset:ui/show-more.png',
        caption: `显示更多（还有${cardItems.length - 5}张）`.slice(0, 40),
        action: { id: 'showMore' },
      })
    }
  }
  const chunks = []
  for (let i = 0; i < cardData.length; i += CHUNK) chunks.push(cardData.slice(i, i + CHUNK))
  const wantedChunks = collapsed ? 1 : Math.max(1, Math.ceil(list.length / CHUNK))
  while (chunks.length < wantedChunks) chunks.push([])
  const origItems = originalsFor(state.originals, list)
  const focus = state.focus
  const focusList = focus
    ? originalsForCard({ group: focus, page: state.focusPage }, cards, state.originals)
    : []
  const focusOriginals = focusList.map((o, i) => origItemOf(o, focus, i, focusList.length))
  const focusCards = focus
    ? cards
        .filter((c) => c.group === focus && c.page === state.focusPage && c.asset)
        .slice(0, 1)
        .map(itemOf)
    : []
  const pages = pagesOf(state.originals, list)
  const fname = filterLabel(state.filter, false)
  const goodsRows = state.focus
    ? (() => {
        const rec = loadRecord(state.focus)
        return rec ? syncGoods(state.focus, rec) : []
      })()
    : []
  const GOODS_PAGE_SIZE = 12
  const goodsPages = Math.max(1, Math.ceil(goodsRows.length / GOODS_PAGE_SIZE))
  state.goodsPages = goodsPages
  if (state.goodsPage >= goodsPages) state.goodsPage = goodsPages - 1
  if (state.goodsPage < 0) state.goodsPage = 0
  const pageStart = state.goodsPage * GOODS_PAGE_SIZE
  const pageRows = goodsRows.slice(pageStart, pageStart + GOODS_PAGE_SIZE)
  state.goodsPageRows = pageRows
  const goods = pageRows.map((r) => ({
    title: `${r.i}. ${r.cn || r.es || r.code || '未命名'}`.slice(0, 40),
    subtitle: `进 ${moneyText(r.cost)} · 税 ${r.tax || 0}% · 利 ${r.profit || 0}%`.slice(0, 60),
    trailing: `建议 $${moneyText(r.price)}`,
    action: { id: 'openGood', args: { i: r.i } },
  }))
  const good = goodsDetail(goodsRows, state.good) || {}
  const recs = scanRecords()
  const [from, to] = rangeOf(state.filter)
  const kept = recs.filter((r) => {
    const t = recordTime(r.rec, r.mtime)
    return t >= from && t < to
  })
  const orders = kept
    .sort((a, b) => recordTime(b.rec, b.mtime) - recordTime(a.rec, a.mtime))
    .slice(0, 30)
    .map((r) => ({
      title: `${r.group} · ${String(r.rec.supplier || '').slice(0, 24)}`.slice(0, 40),
      subtitle: `${reportDateText(recordTime(r.rec, r.mtime))} · ${r.rec.items_count || 0} 行 · $${moneyText(r.rec.total)} · ${r.rec.status || '待确认'}`.slice(0, 70),
      action: { id: 'openOrder', args: { group: r.group } },
    }))
  let summary
  if (recs.length === 0) {
    summary = '还没有单据。点「报单」选一张票据开始。'
  } else if (kept.length === 0) {
    summary = `「${fname}」没有单据，换个时间范围看看。`
  } else {
    summary = `${fname} · ${kept.length} 张单`
  }
  const data = {
    summary,
    filter: state.filter,
    date: state.date,
    page: '0',
    collapse: String(collapsed),
    focus,
    focusCards,
    focusOriginals,
    goods,
    good,
    orders,
    ordersNote: orders.length
      ? `共 ${kept.length} 张单${kept.length > 30 ? '（显示前 30 张）' : ''} · 点一张改价格和商品图`
      : '',
    goodsPage: state.goodsPage,
    goodsPages,
    goodsNote: goodsRows.length
      ? `共 ${goodsRows.length} 项 · 第 ${state.goodsPage + 1}/${goodsPages} 页`
      : '这张单还没有商品行',
  }
  for (let i = 0; i < chunks.length; i++) data[`cards${i}`] = chunks[i]
  return data
}

// 老 App 没有 chips/segmented 时的降级数据。
function buildFallbackData(cards) {
  const list = filteredSorted(cards, state.filter)
  const shown = list.slice(0, CHUNK).filter((c) => c.asset)
  const sel = shown[0] || null
  const origList = sel ? (state.originals.get(sel.group) || []).filter((o) => o.asset) : []
  const groups = new Set(list.map((c) => c.group)).size
  const fname = filterLabel(state.filter, false)
  const summary =
    cards.length === 0
      ? '还没有卡片。'
      : list.length === 0
        ? `「${fname}」没有卡片。`
        : `${fname} · ${groups} 张单 · ${list.length} 页`
  return {
    summaryFallback: summary,
    gallery: shown.map((c) => cardItemOf(c, cards, state.originals)),
    selSrc: sel ? `asset:cards/${sel.asset}` : '',
    selAlt: sel ? sel.caption : '',
    selOrigSrc: origList[0] ? `asset:orig/${origList[0].asset}` : '',
    selOrigAlt: sel ? `${sel.group} · 原单` : '',
  }
}

function loadCards() {
  const cards = scan()
  syncAssets(cards)
  state.originals = scanOriginals(cards)
  syncOriginals(state.originals)
  state.cards = cards
  return cards
}

// 报单面板只看有没有新卡片，不必每 3 秒重扫整个图库。
function ensureCardsFresh() {
  const fresh = scan()
  const s = cardSignature(fresh)
  if (state.cards.length && s === cardsSigSeen) return state.cards
  cardsSigSeen = s
  return loadCards()
}

function fullData(cards) {
  return { ...buildFallbackData(cards), ...buildModernData(cards) }
}

function emitData(emit) {
  const cards = loadCards()
  emit(fullData(cards))
  return cards
}

function cardSignature(cards) {
  const d = new Date()
  const day = `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`
  const origs = []
  for (const [g, list] of state.originals) {
    origs.push(`${g}:${list.map((o) => `${path.basename(o.file)}|${o.size}|${Math.round(o.mtime)}`).join(',')}`)
  }
  return (
    `${day}\n` +
    manifestStamp() +
    '\n' +
    cards.map((c) => `${c.file}|${c.size}|${Math.round(c.mtime)}`).join('\n') +
    '\n' +
    origs.join('\n')
  )
}

export function apply(ctx) {
  ctx.inject(['dshGo'], (ctx) => {
    ctx.dshGo.panel('cards', {
      view: (scope, caps) => {
        const components = Array.isArray(caps?.components) ? caps.components : []
        const hasGallery = components.includes('gallery')
        const hasChips = components.includes('chips')
        const hasDate = components.includes('date')
        const en = String(caps?.locale || '').startsWith('en')
        const title = en ? 'Orders' : '单据'

        if (hasGallery && hasChips) {
          const hasFiles = Array.isArray(caps?.features) && caps.features.includes('files')
          // 商品详情：看大图、改价。
          if (state.focus && state.good > 0) {
            const buttons = [
              { label: en ? 'Auto find this one' : '自动找这张', icon: 'image', action: { id: 'autofind' } },
              { label: en ? 'Back to auto' : '恢复自动', icon: 'refresh', action: { id: 'resetAuto' } },
            ]
            return {
              v: 2,
              type: 'stack',
              title,
              children: [
                {
                  type: 'actions',
                  items: [{ label: en ? 'Back to items' : '返回商品', icon: 'back', action: { id: 'backToGoods' } }],
                },
                { type: 'text', text: { $: 'data.good.title' } },
                { type: 'image', src: { $: 'data.good.src' }, alt: { $: 'data.good.title' }, aspect: 1 },
                { type: 'keyValue', items: { $: 'data.good.kv' } },
                { type: 'actions', items: buttons },
                {
                  type: 'text',
                  text: en
                    ? 'Manual photos are never overwritten by auto search. Use "Back to auto" to redo it.'
                    : '手动换过的图不会被自动流程覆盖；点「恢复自动」才会重新找。',
                  tone: 'muted',
                },
                {
                  type: 'stack',
                  children: [
                    { type: 'number', label: en ? 'Qty' : '数量', bind: 'data.edit.qty', min: 0.01, max: 1000000, step: 1, onChange: { id: 'setQty' } },
                    { type: 'number', label: en ? 'Unit cost (ARS)' : '成本 (ARS)', bind: 'data.edit.cost', min: 0, max: 1000000000, step: 0.01, onChange: { id: 'setCost' } },
                    { type: 'number', label: en ? 'Tax %' : '税率 %', bind: 'data.edit.tax', min: 0, max: 100, step: 0.5, onChange: { id: 'setTax' } },
                    { type: 'number', label: en ? 'Profit %' : '利润 %', bind: 'data.edit.profit', min: -100, max: 1000, step: 1, onChange: { id: 'setProfit' } },
                    { type: 'number', label: en ? 'Price (ARS)' : '售价 (ARS)', bind: 'data.edit.price', min: 0, max: 1000000000, step: 1, onChange: { id: 'setPrice' } },
                  ],
                },
                {
                  type: 'text',
                  text: en ? 'Edits recalculate at once and mark the order 待确认.' : '改一项就重算；改过的单会标回待确认。',
                  tone: 'muted',
                },
              ],
            }
          }

          // 单据商品图网格：点一张进详情。
          if (state.focus && state.goods) {
            const rows = Array.isArray(state.goodsPageRows) ? state.goodsPageRows : []
            const cards = rows.map((r) => ({
              type: 'stack',
              style: { card: 'surface' },
              children: [
                {
                  type: 'row',
                  style: { columns: [1, 3] },
                  children: [
                    { type: 'image', src: r.src, alt: r.cn || r.es || '', aspect: 1 },
                    {
                      type: 'stack',
                      children: [
                        {
                          type: 'text',
                          text: `${r.i}. ${r.cn || r.es || r.code || '未命名'}`.slice(0, 34),
                          style: { maxLines: 2 },
                        },
                        {
                          type: 'text',
                          text: `进 ${moneyText(r.cost)} · 税 ${fmtNum(r.tax)}% · 利 ${fmtNum(r.profit)}%`,
                          tone: 'muted',
                        },
                        {
                          type: 'actions',
                          items: [
                            {
                              label: `建议 $${moneyText(r.price)}`,
                              action: { id: 'openGood', args: { i: r.i } },
                            },
                          ],
                        },
                      ],
                    },
                  ],
                },
                ...(hasFiles
                  ? [{
                      type: 'grid',
                      columns: 2,
                      children: [
                        {
                          type: 'actions',
                          items: [{
                            label: en ? 'Google images' : '谷歌搜图',
                            icon: 'search',
                            action: { id: 'gsearchItem', args: { group: state.focus, i: r.i } },
                          }],
                        },
                        {
                          type: 'actions',
                          items: [{
                            label: en ? 'Replace from album' : '相册换图',
                            icon: 'image',
                            action: { id: 'chooseImgItem', args: { group: state.focus, i: r.i } },
                          }],
                        },
                      ],
                    }]
                  : [{
                      type: 'actions',
                      items: [{
                        label: en ? 'Google images' : '谷歌搜图',
                        icon: 'search',
                        action: { id: 'gsearchItem', args: { group: state.focus, i: r.i } },
                      }],
                    }]),
              ],
            }))
            return {
              v: 2,
              type: 'stack',
              title,
              children: [
                {
                  type: 'actions',
                  items: [
                    { label: en ? 'Back to orders' : '返回单据', icon: 'back', action: { id: 'back' } },
                    { label: en ? 'Original photo' : '看原单', icon: 'document', action: { id: 'openOriginals' } },
                    { label: en ? 'Fill missing photos' : '自动补缺图', icon: 'image', action: { id: 'autofindAll' } },
                  ],
                },
                { type: 'text', text: en ? `Items · ${state.focus}` : `商品明细 · ${state.focus}` },
                { type: 'text', text: { $: 'data.goodsNote' }, tone: 'muted' },
                { type: 'grid', columns: 1, children: cards },
                ...(state.goodsPages > 1
                  ? [{
                      type: 'actions',
                      items: [
                        ...(state.goodsPage > 0
                          ? [{ label: en ? 'Prev' : '上一页', icon: 'back', action: { id: 'goodsPrev' } }]
                          : []),
                        ...(state.goodsPage < state.goodsPages - 1
                          ? [{ label: en ? 'Next' : '下一页', icon: 'play', action: { id: 'goodsNext' } }]
                          : []),
                      ],
                    }]
                  : []),
                {
                  type: 'text',
                  text: en
                    ? 'Tap the suggested price for the photo and edit; Google search and album replace are on each row'
                    : '点建议价进详情看大图、改价；谷歌搜图、相册换图在行内点',
                  tone: 'muted',
                },
              ],
            }
          }

          // 从卡片点进来：只显示这一页卡片自己对应的原单照片。
          if (state.focus) {
            const focus = state.focus
            const focusPage = state.focusPage
            const focusList = originalsForCard({ group: focus, page: focusPage }, state.cards, state.originals)
            return {
              v: 2,
              type: 'stack',
              title,
              children: [
                {
                  type: 'actions',
                  items: [
                    { label: en ? 'Back to orders' : '返回单据', icon: 'back', action: { id: 'back' } },
                    { label: en ? 'Edit items' : '商品明细', icon: 'edit', style: 'primary', action: { id: 'openGoods' } },
                  ],
                },
                {
                  type: 'text',
                  text: en
                    ? `Original · ${focus}${focusList.length > 1 ? ` · ${focusList.length} photos` : ''}`
                    : `原单对照 · ${focus}${focusList.length > 1 ? ` · ${focusList.length} 张` : ''}`,
                },
                focusList.length > 0
                  ? {
                      type: 'gallery',
                      columns: 2,
                      aspect: 0.62,
                      items: { $: 'data.focusOriginals' },
                    }
                  : {
                      type: 'callout',
                      text: en ? 'No original photo for this order yet.' : '这张单还没有原单照片。',
                      tone: 'info',
                    },
              ],
            }
          }

          const current = state.cards.length ? state.cards : scan()
          const list = filteredSorted(current, state.filter)
          const collapsed = !state.expanded
          const galleryCount = collapsed ? 1 : Math.max(1, Math.ceil(list.length / CHUNK))
          const children = [
            {
              type: 'chips',
              label: en ? 'Time' : '时间',
              bind: 'data.filter',
              options: FILTERS.map((f) => ({ label: en ? f.en : f.zh, value: f.value })),
              onChange: { id: 'filter' },
            },
          ]
          if (hasDate) {
            children.push({
              type: 'date',
              label: en ? 'Date' : '按日期',
              bind: 'data.date',
              placeholder: en ? 'Pick a date' : '选择日期',
              onChange: { id: 'date' },
            })
          }
          children.push({ type: 'callout', text: { $: 'data.summary' }, tone: 'info' })
          children.push({ type: 'text', text: { $: 'data.ordersNote' }, tone: 'muted' })
          children.push({ type: 'list', items: { $: 'data.orders' } })
          return { v: 2, type: 'stack', title, children }
        }

        // 老 App：普通按钮筛选。
        const controls = [
          {
            type: 'actions',
            items: [
              { label: en ? 'All' : '全部', action: { id: 'filter', args: { mode: 'all' } } },
              { label: en ? 'Today' : '今天', action: { id: 'filter', args: { mode: 'today' } } },
              { label: en ? 'Yesterday' : '昨天', action: { id: 'filter', args: { mode: 'yesterday' } } },
              { label: en ? 'This week' : '本周', action: { id: 'filter', args: { mode: 'week' } } },
            ],
          },
          {
            type: 'actions',
            items: [
              { label: en ? 'This month' : '本月', action: { id: 'filter', args: { mode: 'month' } } },
            ],
          },
        ]
        return {
          v: 2,
          type: 'stack',
          title,
          children: [
            { type: 'callout', text: { $: 'data.summaryFallback' }, tone: 'info' },
            ...controls,
            { type: 'gallery', columns: 3, aspect: 0.62, items: { $: 'data.gallery' } },
          ],
        }
      },
      data: (scope, emit) => {
        let cards = emitData(emit)
        let sig = `${cardSignature(cards)}\n${goodsSignature(state.focus)}`
        const localTimer = setInterval(() => {
          try {
            const next = scan()
            const nextSig = `${cardSignature(next)}\n${goodsSignature(state.focus)}`
            if (nextSig === sig) return
            sig = nextSig
            cards = loadCards()
            sig = `${cardSignature(cards)}\n${goodsSignature(state.focus)}`
            emit(fullData(cards))
          } catch {}
        }, POLL_MS)
        if (localTimer.unref) localTimer.unref()
        return () => clearInterval(localTimer)
      },
      actions: {
        showMore: () => {
          state.expanded = true
          const cards = loadCards()
          return [
            { type: 'patch', id: 'cards', data: fullData(cards) },
            { type: 'refresh', id: 'cards' },
          ]
        },
        showLess: () => {
          state.expanded = false
          const cards = loadCards()
          return [
            { type: 'patch', id: 'cards', data: fullData(cards) },
            { type: 'refresh', id: 'cards' },
          ]
        },
        openOrig: (scope, event) => {
          const raw = event?.value
          const group = typeof raw === 'string' ? raw : raw?.group
          const page = Number(typeof raw === 'object' && raw ? raw.page : 1)
          if (typeof group === 'string' && group) {
            state.focus = group
            state.focusPage = Number.isFinite(page) && page >= 1 ? Math.floor(page) : 1
            state.goods = false
            state.good = 0
            state.goodsPage = 0
          }
          const cards = loadCards()
          return [
            { type: 'patch', id: 'cards', data: fullData(cards) },
            { type: 'refresh', id: 'cards' },
          ]
        },
        back: () => {
          state.focus = ''
          state.focusPage = 1
          state.goods = false
          state.good = 0
          state.goodsPage = 0
          const cards = loadCards()
          return [
            { type: 'patch', id: 'cards', data: fullData(cards) },
            { type: 'refresh', id: 'cards' },
          ]
        },
        filter: (scope, event) => {
          const raw = event?.value
          const mode = typeof raw === 'string' ? raw : raw?.value ?? raw?.mode
          if (FILTERS.some((f) => f.value === mode)) {
            state.filter = mode
            state.date = ''
            state.page = 0
            state.focus = ''
            state.goods = false
            state.good = 0
            state.goodsPage = 0
            state.expanded = false
          }
          const cards = loadCards()
          return [
            { type: 'patch', id: 'cards', data: fullData(cards) },
            { type: 'refresh', id: 'cards' },
          ]
        },
        date: (scope, event) => {
          const raw = event?.value
          const value = typeof raw === 'string' ? raw : raw?.value
          const valid = dateText(value)
          state.date = valid
          state.filter = valid ? 'date' : 'all'
          state.page = 0
          state.focus = ''
          state.goods = false
          state.good = 0
          state.goodsPage = 0
          state.expanded = false
          const cards = loadCards()
          return [
            { type: 'patch', id: 'cards', data: fullData(cards) },
            { type: 'refresh', id: 'cards' },
          ]
        },
        page: (scope, event) => {
          const raw = event?.value
          const v = Number(typeof raw === 'string' ? raw : raw?.value)
          if (Number.isFinite(v) && v >= 0) state.page = Math.floor(v)
          const cards = loadCards()
          return [
            { type: 'patch', id: 'cards', data: fullData(cards) },
            { type: 'refresh', id: 'cards' },
          ]
        },
        openOrder: (scope, event) => {
          const raw = event?.value
          const group = typeof raw === 'string' ? raw : raw?.group
          if (typeof group === 'string' && group) {
            state.focus = group
            state.focusPage = 1
            state.goods = true
            state.good = 0
            state.goodsPage = 0
          }
          const cards = loadCards()
          return [
            { type: 'patch', id: 'cards', data: fullData(cards) },
            { type: 'refresh', id: 'cards' },
          ]
        },
        openOriginals: () => {
          state.goods = false
          state.good = 0
          const cards = loadCards()
          return [
            { type: 'patch', id: 'cards', data: fullData(cards) },
            { type: 'refresh', id: 'cards' },
          ]
        },
        setQty: (scope, event) => applyEdit('qty', event),
        setCost: (scope, event) => applyEdit('cost', event),
        setTax: (scope, event) => applyEdit('tax', event),
        setProfit: (scope, event) => applyEdit('profit', event),
        setPrice: (scope, event) => applyEdit('price', event),
        openGoods: () => {
          state.goods = true
          state.good = 0
          state.goodsPage = 0
          const cards = loadCards()
          return [
            { type: 'patch', id: 'cards', data: fullData(cards) },
            { type: 'refresh', id: 'cards' },
          ]
        },
        openGood: (scope, event) => {
          const raw = event?.value
          const i = Number(typeof raw === 'object' && raw ? raw.i : raw)
          if (Number.isFinite(i) && i >= 1) state.good = Math.floor(i)
          const cards = loadCards()
          return [
            { type: 'patch', id: 'cards', data: fullData(cards) },
            { type: 'refresh', id: 'cards' },
          ]
        },
        backGoods: () => {
          state.good = 0
          state.goods = false
          const cards = loadCards()
          return [
            { type: 'patch', id: 'cards', data: fullData(cards) },
            { type: 'refresh', id: 'cards' },
          ]
        },
        backToGoods: () => {
          state.good = 0
          const cards = loadCards()
          return [
            { type: 'patch', id: 'cards', data: fullData(cards) },
            { type: 'refresh', id: 'cards' },
          ]
        },
        goodsPrev: () => {
          if (state.goodsPage > 0) state.goodsPage -= 1
          const cards = loadCards()
          return [
            { type: 'patch', id: 'cards', data: fullData(cards) },
            { type: 'refresh', id: 'cards' },
          ]
        },
        goodsNext: () => {
          if (state.goodsPage < state.goodsPages - 1) state.goodsPage += 1
          const cards = loadCards()
          return [
            { type: 'patch', id: 'cards', data: fullData(cards) },
            { type: 'refresh', id: 'cards' },
          ]
        },
        gsearch: () => {
          const rec = loadRecord(state.focus)
          const it = rec && rec.items ? rec.items[state.good - 1] : null
          if (!it) return { toast: '没有这个商品' }
          const q = String(it.es || it.cn || it.code || '').trim()
          if (!q) return { toast: '这一行没有商品名' }
          return { link: `https://www.google.com/search?tbm=isch&hl=es&gl=ar&q=${encodeURIComponent(q)}` }
        },
        gsearchItem: (scope, event) => {
          const raw = event?.value || {}
          const group = String(raw.group || state.focus || '')
          const idx = Number(raw.i)
          const rec = group ? loadRecord(group) : null
          const it = rec && rec.items ? rec.items[(Number.isFinite(idx) && idx >= 1 ? Math.floor(idx) : state.good) - 1] : null
          if (!it) return { toast: '没有这个商品' }
          const q = String(it.es || it.cn || it.code || '').trim()
          if (!q) return { toast: '这一行没有商品名' }
          return { link: `https://www.google.com/search?tbm=isch&hl=es&gl=ar&q=${encodeURIComponent(q)}` }
        },
        autofind: () => {
          const recPath = recordFile(state.focus)
          const rec = loadRecord(state.focus)
          const it = rec && rec.items ? rec.items[state.good - 1] : null
          if (!recPath || !it) return { toast: '没有这个商品' }
          if (it.img_source === 'manual') return { toast: '这张是手动图，用「恢复自动」' }
          autoImgBg(recPath, ['--index', String(state.good)])
          return { toast: '正在找这张图…' }
        },
        autofindAll: () => {
          const recPath = recordFile(state.focus)
          if (!recPath || !loadRecord(state.focus)) return { toast: '没有这张单的记录' }
          autoImgBg(recPath)
          return { toast: '正在补缺图…' }
        },
        resetAuto: () => {
          const recPath = recordFile(state.focus)
          if (!recPath || !loadRecord(state.focus)) return { toast: '没有这张单的记录' }
          const r = spawnSync(
            PY,
            [path.join(SCRIPTS_DIR, 'setimg.py'), recPath, '--index', String(state.good), '--reset'],
            { encoding: 'utf8', timeout: 4000 },
          )
          if (r.status !== 0) return { toast: '恢复失败' }
          autoImgBg(recPath, ['--index', String(state.good)])
          return { toast: '已恢复自动找图' }
        },
        chooseImg: () => ({ type: 'pickImage', action: 'pickImg', maxFiles: 1 }),
        chooseImgItem: (scope, event) => {
          const raw = event?.value || {}
          const group = String(raw.group || state.focus || '')
          const idx = Number(raw.i)
          if (!recordFile(group) || !Number.isFinite(idx) || idx < 1) return { toast: '先选一个商品' }
          state.imgPickTarget = { group, i: Math.floor(idx) }
          return { type: 'pickImage', action: 'pickImg', maxFiles: 1 }
        },
        pickImg: async (scope, event) => {
          const target = state.imgPickTarget
          state.imgPickTarget = null
          const raw = event?.value
          if (!raw || raw.status !== 'selected' || !Array.isArray(raw.files) || !raw.files.length) {
            return { toast: raw && raw.status === 'cancelled' ? '没有选图' : '选图没有成功' }
          }
          const group = (target && target.group) || state.focus
          const goodIdx = (target && target.i) || state.good
          const recPath = recordFile(group)
          if (!recPath || !goodIdx) return { toast: '先选一个商品' }
          try {
            const bytes = await ctx.dshGo.readPickedFile(raw.files[0].handle)
            const media = String(raw.files[0].mediaType || '')
            const ext = /png/i.test(media) ? 'png' : /webp/i.test(media) ? 'webp' : 'jpg'
            const tmp = path.join(os.tmpdir(), `dsh-go-good-${process.pid}-${Date.now()}.${ext}`)
            fs.writeFileSync(tmp, Buffer.from(bytes))
            const r = spawnSync(
              PY,
              [path.join(SCRIPTS_DIR, 'setimg.py'), recPath, '--index', String(goodIdx), '--file', tmp],
              { encoding: 'utf8', timeout: 8000 },
            )
            try { fs.rmSync(tmp, { force: true }) } catch {}
            if (r.status !== 0) return { toast: '换图没有成功' }
            return [{ toast: '已换图' }, { type: 'refresh', id: 'cards' }]
          } catch {
            return { toast: '换图没有成功' }
          }
        },
      },
    })

    ctx.dshGo.panel('baodian', {
      view: (scope, caps) => {
        const en = String(caps?.locale || '').startsWith('en')
        const hasFiles = Array.isArray(caps?.features) && caps.features.includes('files')
        const title = en ? 'New report' : '报单'
        if (state.reportBusy && !state.reportCache && !state.reportJobs.length) {
          return {
            v: 2,
            type: 'stack',
            title,
            children: [
              {
                type: 'steps',
                items: [
                  { label: en ? 'Read photo' : '读取照片', status: 'done' },
                  { label: en ? 'OCR' : 'OCR 识别', status: 'current' },
                  { label: en ? 'Parse & price' : '解析核价', status: 'todo' },
                  { label: en ? 'List items' : '整理明细', status: 'todo' },
                ],
              },
              {
                type: 'callout',
                text: en ? 'Recognising on this phone. Usually a few seconds.' : '正在本机识别，通常几秒。识别完会自己出结果。',
                tone: 'info',
              },
              {
                type: 'actions',
                items: [{ label: en ? 'Back' : '返回', icon: 'back', action: { id: 'resetReport' } }],
              },
            ],
          }
        }
        if (state.reportCache) {
          const ok = state.reportCache.ok
          if (!ok) {
            return {
              v: 2,
              type: 'stack',
              title,
              children: [
                { type: 'callout', text: { $: 'data.error' }, tone: 'bad' },
                { type: 'text', text: en ? 'The photo was not saved into any order.' : '这张照片没有写成单据，可以换一张再试。', tone: 'muted' },
                {
                  type: 'actions',
                  items: [
                    ...(hasFiles
                      ? [{ label: en ? 'Try another' : '换一张', icon: 'camera', style: 'primary', action: { id: 'chooseBill' } }]
                      : []),
                    { label: en ? 'Back' : '返回', icon: 'back', action: { id: 'resetReport' } },
                  ],
                },
              ],
            }
          }
          return {
            v: 2,
            type: 'stack',
            title,
            children: [
              { type: 'text', text: { $: 'data.numero' }, style: { size: 'title', weight: 'bold' } },
              { type: 'text', text: { $: 'data.supplier' }, tone: 'muted' },
              { type: 'callout', text: { $: 'data.headline' }, tone: { $: 'data.tone' } },
              {
                type: 'row',
                children: [
                  { type: 'metric', label: en ? 'Invoice total' : '票面总额', value: { $: 'data.total' } },
                  { type: 'metric', label: en ? 'Suggested retail' : '建议零售', value: { $: 'data.venta' } },
                ],
              },
              { type: 'keyValue', items: { $: 'data.kv' } },
              { type: 'text', text: { $: 'data.itemsNote' }, tone: 'muted' },
              { type: 'list', items: { $: 'data.items' } },
              { type: 'text', text: { $: 'data.problemNote' }, tone: 'muted' },
              { type: 'list', items: { $: 'data.problems' } },
              {
                type: 'actions',
                items: [
                  {
                    label: en ? 'Edit items' : '编辑商品',
                    icon: 'edit',
                    style: 'primary',
                    action: { id: 'openReportInCards' },
                  },
                  { label: en ? 'Original photo' : '看原单', icon: 'document', action: { id: 'openReportOriginals' } },
                  ...(hasFiles
                    ? [{ label: en ? 'New report' : '再报一张', icon: 'camera', action: { id: 'chooseBill' } }]
                    : []),
                  { label: en ? 'Back' : '返回', icon: 'back', action: { id: 'resetReport' } },
                ],
              },
              ...(hasFiles
                ? []
                : [{ type: 'callout', text: en ? 'Album picking needs a newer App.' : '当前 App 版本没有相册选图，先更新 App。', tone: 'warn' }]),
            ],
          }
        }
        if (state.reportJobs.length > 1) {
          return {
            v: 2,
            type: 'stack',
            title,
            children: [
              { type: 'callout', text: { $: 'data.batchHeadline' }, tone: { $: 'data.batchTone' } },
              {
                type: 'text',
                text: en
                  ? 'Each photo is recognised as its own invoice. Tap one to check it. Two pages of the same invoice are treated as two; a repeated number is flagged, not overwritten.'
                  : '每张照片按一张单识别，点开一张核对；同一张单拍成两页会被当成两单，重复单号会提示已存在。',
                tone: 'muted',
              },
              { type: 'list', items: { $: 'data.batchItems' } },
              {
                type: 'actions',
                items: [
                  ...(hasFiles
                    ? [{ label: en ? 'Pick more' : '再选几张', icon: 'camera', style: 'primary', action: { id: 'chooseBill' } }]
                    : []),
                  { label: en ? 'Back' : '返回', icon: 'back', action: { id: 'resetReport' } },
                ],
              },
            ],
          }
        }
        const children = [
          {
            type: 'callout',
            text: en
              ? 'Pick one or up to 4 invoice photos from the album. Each is recognised and priced on this phone; drafts only, nothing is booked automatically.'
              : '选一张或从相册多选，最多 4 张票据照片；本机逐张识别并核价，只出待确认草稿，不会自动入账。',
            tone: 'info',
          },
        ]
        if (hasFiles) {
          children.push({
            type: 'actions',
            items: [
              {
                label: en ? 'Pick invoice photos' : '选票据照片（可多选）',
                icon: 'camera',
                style: 'primary',
                action: { id: 'chooseBill' },
              },
            ],
          })
        } else {
          children.push({
            type: 'callout',
            text: en ? 'Album picking needs a newer App.' : '当前 App 版本没有相册选图，先更新 App。',
            tone: 'warn',
          })
        }
        children.push({ type: 'text', text: en ? 'Recent' : '最近报单', style: { size: 'title', weight: 'bold' } })
        if (recentReports().length === 0) {
          children.push({
            type: 'callout',
            text: en ? 'No report yet. Pick an invoice photo above to start.' : '还没有报单，从上面选一张票据开始。',
            tone: 'info',
          })
        }
        children.push({ type: 'list', items: { $: 'data.recent' } })
        children.push({
          type: 'text',
          text: en
            ? 'Recognition runs locally. Items with doubt are listed, and the photo stays as the original for checking.'
            : '识别在本机完成；有疑问的商品行会列出来，原图留作对照。',
          tone: 'muted',
        })
        return { v: 2, type: 'stack', title, children }
      },
      data: (scope, emit) => {
        let sig = ''
        const push = () => {
          const d = buildReportPayload()
          const s = JSON.stringify(d)
          if (s !== sig) {
            sig = s
            emit(d)
          }
        }
        push()
        const timer = setInterval(() => {
          try { push() } catch {}
        }, 3000)
        if (timer.unref) timer.unref()
        return () => clearInterval(timer)
      },
      actions: {
        chooseBill: () => ({ type: 'pickImage', action: 'pickBill', maxFiles: 4 }),
        pickBill: async (scope, event) => {
          const raw = event?.value
          if (!raw || raw.status !== 'selected' || !Array.isArray(raw.files) || !raw.files.length) {
            return { toast: raw && raw.status === 'cancelled' ? '没有选图' : '选图没有成功' }
          }
          cancelBatch()
          const picked = raw.files.slice(0, 4)
          const jobs = []
          for (const f of picked) {
            let bytes
            try {
              bytes = await ctx.dshGo.readPickedFile(f.handle)
            } catch {
              continue
            }
            const media = String(f.mediaType || '')
            const ext = /png/i.test(media) ? 'png' : /webp/i.test(media) ? 'webp' : 'jpg'
            const jobDir = path.join(REPORT_DIR, `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`)
            fs.mkdirSync(jobDir, { recursive: true })
            const photo = path.join(jobDir, `invoice.${ext}`)
            fs.writeFileSync(photo, Buffer.from(bytes))
            jobs.push({ dir: jobDir, photo, name: String(f.name || ''), startedAt: 0, error: '', pid: 0 })
          }
          if (!jobs.length) return { toast: '照片没有读进来' }
          state.reportCache = null
          state.reportJob = ''
          if (jobs.length === 1) {
            const job = jobs[0]
            state.reportJobs = []
            state.reportJob = job.dir
            state.reportBusy = true
            state.reportAt = Date.now()
            startOcrJob(job.photo, job.dir, () => {
              state.reportBusy = false
              state.reportCache = { ok: false, error: '本机识别程序没有启动' }
            })
            return [{ toast: '已选照片，开始识别' }, { type: 'refresh', id: 'baodian' }]
          }
          state.reportJobs = jobs
          state.reportBusy = true
          state.reportAt = Date.now()
          pumpBatch()
          ensureBatchTimer()
          return [{ toast: `已选 ${jobs.length} 张照片，开始逐张识别` }, { type: 'refresh', id: 'baodian' }]
        },
        resetReport: () => {
          // 多选结果里点开一张后返回：回到这一批的列表
          if (state.reportCache && state.reportJobs.length > 1) {
            state.reportCache = null
            state.reportJob = ''
            state.reportAt = 0
            return { type: 'refresh', id: 'baodian' }
          }
          cancelBatch()
          state.reportCache = null
          state.reportJob = ''
          state.reportBusy = false
          state.reportAt = 0
          return { type: 'refresh', id: 'baodian' }
        },
        retryJob: (scope, event) => {
          const raw = event?.value
          const dir = safeReportDir(typeof raw === 'string' ? raw : raw?.dir)
          const it = state.reportJobs.find((x) => x.dir === dir)
          if (!it) return { toast: '找不到这张照片' }
          if (it.pid) {
            try { process.kill(it.pid, 'SIGTERM') } catch {}
          }
          it.pid = 0
          it.startedAt = 0
          it.error = ''
          state.reportJob = ''
          state.reportCache = null
          state.reportBusy = true
          state.reportAt = Date.now()
          pumpBatch()
          ensureBatchTimer()
          return { type: 'refresh', id: 'baodian' }
        },
        openJob: (scope, event) => {
          const raw = event?.value
          const dir = safeReportDir(typeof raw === 'string' ? raw : raw?.dir)
          if (!dir) return { toast: '找不到这次报单' }
          if (!state.reportJobs.some((x) => x.dir === dir)) cancelBatch()
          state.reportJob = dir
          state.reportCache = reportResult(dir)
          state.reportBusy = !state.reportCache
          state.reportAt = state.reportCache ? 0 : Date.now()
          return { type: 'refresh', id: 'baodian' }
        },
        openReportInCards: () => {
          const r = state.reportCache
          if (!r || !r.numero) return { toast: '这张单还没有单号' }
          state.focus = String(r.numero)
          state.focusPage = 1
          state.goods = true
          state.good = 0
          state.goodsPage = 0
          state.expanded = true
          loadCards()
          return [{ type: 'refresh', id: 'cards' }, { open: 'panel:cards' }]
        },
        openItem: (scope, event) => {
          const raw = event?.value
          const group = raw?.group
          const i = Number(raw?.i)
          if (!group || !Number.isFinite(i) || i < 1) return { toast: '找不到这个商品' }
          state.focus = String(group)
          state.focusPage = 1
          state.goods = true
          state.good = Math.floor(i)
          state.goodsPage = Math.floor((Math.floor(i) - 1) / 12)
          state.expanded = true
          loadCards()
          return [{ type: 'refresh', id: 'cards' }, { open: 'panel:cards' }]
        },
        openReportOriginals: () => {
          const r = state.reportCache
          if (!r || !r.numero) return { toast: '这张单还没有单号' }
          state.focus = String(r.numero)
          state.focusPage = 1
          state.goods = false
          state.good = 0
          state.goodsPage = 0
          state.expanded = true
          loadCards()
          return [{ type: 'refresh', id: 'cards' }, { open: 'panel:cards' }]
        },
      },
    })
  })
}
