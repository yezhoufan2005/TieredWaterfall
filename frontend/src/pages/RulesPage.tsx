import { useEffect, useState } from 'react'
import { BookOpen } from 'lucide-react'
import { AppShell } from '../app/AppShell'
import { RuleCatalog } from '../Dialogs'
import { baseVersion, getCatalog, type Catalog } from '../api'

export function RulesPage() {
  const [catalog, setCatalog] = useState<Catalog>()
  const [error, setError] = useState('')
  useEffect(() => {
    getCatalog().then(setCatalog).catch(failure => setError(failure instanceof Error ? failure.message : '规则目录加载失败'))
  }, [])
  const mode = catalog ? (baseVersion(catalog) === 'reference-v1' ? '仅内置参考' : catalog.version.startsWith('sl323-') ? '本地标准库' : '演示目录') : undefined
  const ruleCount = catalog ? Object.values(catalog.rules).reduce((sum, options) => sum + options.length, 0)
    + Object.keys(catalog.fieldRules ?? {}).length + Object.keys(catalog.projectRules ?? {}).length : 0
  return <AppShell route={{ page: 'rules' }} mode={mode}>
    <div className="page">
      <div className="page-head">
        <div><h1>标准与规则</h1><p className="muted">查看标准字段、最低参考、规则候选和本项目批准的项目规则</p></div>
      </div>
      {error ? <p className="error" role="alert">{error}</p> : !catalog ? <div className="loading-card">正在载入规则目录…</div>
        : <section className="card rules-page">
          <div className="card-head">
            <h2><BookOpen size={18}/>规则目录</h2>
            <small>版本 {catalog.version} · 规则 {ruleCount} 条 · 标准字段 {Object.keys(catalog.fields ?? {}).length} 项</small>
          </div>
          <p className="muted">标准字段和规则来自本地标准资料，项目规则由人工批准后生效；规则只提供判定依据，人工复核结论单独记录</p>
          <RuleCatalog catalog={catalog}/>
        </section>}
    </div>
  </AppShell>
}
