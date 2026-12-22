/** CSS with no comments, so a rule named in a comment is not read as a rule. */
export const withoutCssComments = (css: string) => css.replace(/\/\*[\s\S]*?\*\//g, '')
