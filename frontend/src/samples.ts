import type { Field } from './api'

const examples = [
  ['ST_SED_R', '含沙量表', 'S', '断面平均含沙量，单位 kg/m³'],
  ['ST_RIVER_R', '河道水情表', 'Z', '实时水位'],
  ['ST_FORECAST_F', '水情预报成果表', 'Z', '预报水位'],
  ['DEMO_STATION', '测站基本信息', 'STNM', '测站名称'],
  ['DEMO_IRR', '灌区信息', 'IRNM', '灌区名称'],
  ['ST_TEMP_E', '', 'RD3', ''],
  ['DEMO_RAIN', '降雨监测', 'DRP', '时段降水量'],
  ['DEMO_BASIN', '流域信息', 'BSNM', '流域名称'],
  ['DEMO_FLOW', '日流量统计', 'DQ', '日平均流量'],
  ['DEMO_RAIN', '降雨监测', 'TM', '记录时间'],
  ['DEMO_STATION', '测站基本信息', 'TYPE', '测站类型'],
  ['DEMO_FLOW', '日流量统计', 'NOTE', ''],
]

export const samples: Field[] = examples.map(([table, tableNote, code, note], index) => ({
  id: index + 2, table, tableNote, code, note,
}))
