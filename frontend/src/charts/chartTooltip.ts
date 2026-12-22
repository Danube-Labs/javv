/** The tooltip of each chart (issue 1272).
 *
 * The frontend server sends a policy (`style-src`, server/serve.mjs) that refuses a `style`
 * attribute in HTML. The default tooltip of ECharts is HTML with such attributes, so a deployed
 * JAVV showed bare text with no dots. This formatter returns DOM nodes. It writes each text with
 * `textContent`. The `.chart-tip` rules of base.css give the layout. The script sets one style
 * only: the color of each dot, through a property of `element.style`. The policy allows that.
 *
 * Do not give `position` a named place, for example 'top'. On an item tooltip, ECharts then adds
 * its arrow as HTML with a style attribute, and the policy refuses it. */
import type { TooltipComponentOption } from 'echarts'

import { fmt } from '@/lib/format'
import { CHART_UI } from '@/styles/tokens'

/** The fields that the tooltip reads from a parameter of an ECharts formatter. */
export interface TooltipParam {
  /** An axis tooltip: the label of the category under the pointer. */
  axisValueLabel?: string
  seriesName?: string
  /** An item tooltip: the name of the item under the pointer, for example a part of the donut. */
  name?: string
  /** A plain color is a string. A gradient is an object, and its dot gets no color. */
  color?: unknown
  value?: unknown
  /** An item tooltip of a pie: the share of the item, in percent. */
  percent?: number
  /** The data item of the point. An item `{ value, tip }` adds its `tip` after the value, as the
   *  runs of Scan ingest: "trivy 27 · 2 runs" (issue 1409). */
  data?: unknown
}

function el(tag: string, cls: string, text?: string): HTMLElement {
  const node = document.createElement(tag)
  node.className = cls
  if (text !== undefined) node.textContent = text
  return node
}

const valueText = (v: unknown): string =>
  typeof v === 'number' && Number.isFinite(v) ? fmt(v) : '-'

const tipOf = (data: unknown): string | null =>
  typeof data === 'object' && data !== null && typeof (data as { tip?: unknown }).tip === 'string'
    ? (data as { tip: string }).tip
    : null

function row(p: TooltipParam, name: string): HTMLElement {
  const line = el('div', 'chart-tip-row')
  const dot = el('span', 'chart-tip-dot')
  if (typeof p.color === 'string') dot.style.backgroundColor = p.color
  const tip = tipOf(p.data)
  const value = tip ? `${valueText(p.value)} · ${tip}` : valueText(p.value)
  line.append(dot, el('span', 'chart-tip-name', name), el('span', 'chart-tip-val', value))
  if (typeof p.percent === 'number' && Number.isFinite(p.percent)) line.append(el('span', 'chart-tip-share', `${p.percent}%`))
  return line
}

/** The formatter. An axis tooltip shows the label of its category as a head, then one row for each
 * series. `unit` names what the values count, after the label: "14 Nov · scans". A bare number
 * next to a scanner name was read as findings or images (issue 1292). An item tooltip, for
 * example of the donut, is one row with the share of the item, and has no head.
 * With no rows, it returns an empty string: ECharts then shows no box, as it did with its own
 * tooltip. An empty element gives a dark box with nothing in it. */
export function tooltipContent(params: TooltipParam | TooltipParam[], unit?: string): HTMLElement | '' {
  const root = el('div', 'chart-tip')
  if (Array.isArray(params)) {
    if (!params.length) return ''
    const label = params[0]?.axisValueLabel ?? ''
    root.append(el('div', 'chart-tip-head', unit ? `${label} · ${unit}` : label))
    for (const p of params) root.append(row(p, p.seriesName ?? ''))
  } else {
    root.append(row(params, params.name ?? ''))
  }
  return root
}

/** The tooltip option that each chart builder uses. `unit` goes in the head of an axis tooltip.
 * ECharts calls a formatter as (params, asyncTicket, callback), and the ticket of an axis tooltip
 * is a random number as a string. So the formatter passes on only the params, never the ticket as
 * a unit. */
export function chartTooltip(trigger: 'axis' | 'item', unit?: string): TooltipComponentOption {
  const formatter = (p: TooltipParam | TooltipParam[]) => tooltipContent(p, unit)
  return {
    trigger,
    backgroundColor: CHART_UI.tooltipBg,
    borderWidth: 0,
    // the floating level of the layered shadows (issue 1347): ECharts draws a black side shadow by
    // default. The box takes --dd-shadow through CSSOM, which the style policy of the server allows
    shadowBlur: 0,
    shadowColor: 'transparent',
    extraCssText: 'box-shadow: var(--dd-shadow);',
    textStyle: { color: CHART_UI.tooltipFg, fontSize: 11 },
    formatter: formatter as unknown as TooltipComponentOption['formatter'],
  }
}
