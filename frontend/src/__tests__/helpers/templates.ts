/** The elements of the templates of the app, read from the source of each component. */
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative, resolve } from 'node:path'

import { parse as parseSfc } from 'vue/compiler-sfc'

const SRC = resolve(process.cwd(), 'src')

export interface TemplateElement {
  /** the component, as a path under `src/` */
  file: string
  line: number
  tag: string
  /** the fixed classes, not the ones of a `:class` binding */
  classes: string[]
  /** the expression of `:class`, or an empty string */
  classExpr: string
  attrs: Record<string, string>
  /** the events with a handler, such as `click`. A bare `@click.stop` has none */
  events: string[]
  /** a bare `@click.stop`: a click on the element ends there */
  stopsClick: boolean
  /** the tags around the element, the nearest one last */
  parents: string[]
}

/* eslint-disable-next-line @typescript-eslint/no-explicit-any -- the compiler does not export its node types here */
type Node = any
const ELEMENT = 1
const ATTRIBUTE = 6
const DIRECTIVE = 7

export function vueFiles(dir = SRC): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return vueFiles(path)
    return name.endsWith('.vue') ? [relative(SRC, path).split('\\').join('/')] : []
  })
}

export function templateElements(file: string, source = readFileSync(join(SRC, file), 'utf8')): TemplateElement[] {
  const out: TemplateElement[] = []
  const visit = (node: Node, parents: string[]) => {
    if (node.type === ELEMENT) {
      const props: Node[] = node.props
      const attrs = Object.fromEntries(props.filter((p) => p.type === ATTRIBUTE).map((p) => [p.name, p.value?.content ?? '']))
      const directives = props.filter((p) => p.type === DIRECTIVE)
      out.push({
        file,
        line: node.loc.start.line,
        tag: node.tag,
        classes: (attrs.class ?? '').split(/\s+/).filter(Boolean),
        classExpr: directives.find((p) => p.name === 'bind' && p.arg?.content === 'class')?.exp?.content ?? '',
        attrs,
        events: directives.filter((p) => p.name === 'on' && p.arg && p.exp).map((p) => p.arg.content),
        stopsClick: directives.some((p) => p.name === 'on' && p.arg?.content === 'click' && !p.exp),
        parents,
      })
    }
    const inner = node.type === ELEMENT ? [...parents, node.tag] : parents
    for (const child of node.children ?? []) visit(child, inner)
  }
  const ast = parseSfc(source).descriptor.template?.ast
  if (ast) visit(ast, [])
  return out
}
