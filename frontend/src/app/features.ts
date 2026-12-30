import { useEffect, useState } from 'react'
import { getFeatures, type Features } from '../lib/api'

// 与后端默认值一致，后端不可用时界面仍能按默认开关渲染
const defaults: Features = {
  batchProcessing: true,
  evaluationCenter: true,
  reportBatchCreate: false,
  advancedAnalytics: false,
  darkMode: false,
  commandPalette: false,
  demoMode: true,
}

let cached: Features | undefined
let pending: Promise<Features> | undefined

function load() {
  if (cached) return Promise.resolve(cached)
  pending ??= getFeatures().then(value => {
    cached = value
    return value
  }).catch(() => {
    // 请求失败时不缓存默认值，后续调用可重试
    pending = undefined
    return defaults
  })
  return pending
}

export function useFeatures(): Features {
  const [features, setFeatures] = useState<Features>(cached ?? defaults)
  useEffect(() => {
    let stopped = false
    load().then(value => { if (!stopped) setFeatures(value) })
    return () => { stopped = true }
  }, [])
  return features
}
