/** Tolerant join marker parser used by the Plan-B judge. */
import { parseJoinMark } from '../lib/index.js'

const failures = []
function check(condition, label) {
  if (condition) console.log('ok   ' + label)
  else { failures.push(label); console.log('FAIL ' + label) }
}

const variants = ['[[join:2]]', '[[join: 2)]]', '[[join:2)]', '[[join：2）]]', '[[join 2]]', '[[join:2]', '[[join:2))]]']
for (const raw of variants) {
  const parsed = parseJoinMark(raw + '\n想接一句')
  check(parsed.score === 2 && parsed.text === '想接一句', raw + ' -> score 2')
}
check(parseJoinMark('[[join:0]]\n太像私聊').score === 0, 'score 0 stays silent')
check(parseJoinMark('REPLY\n理由').score === null, 'legacy REPLY still unscored')
const normal = '正常聊天提到 join 不是标记'
const parsedNormal = parseJoinMark(normal)
check(parsedNormal.score === null && parsedNormal.text === normal, 'normal text untouched')
check(parseJoinMark('[[join:5]]').score === null, 'out-of-range score is not accepted')
const inline = '正文里引用 [[join:2]] 只是字面文字'
const parsedInline = parseJoinMark(inline)
check(parsedInline.score === null && parsedInline.text === inline, 'marker in the middle of prose is not a directive')
const fenced = '```text\n[[join:2]]\n```'
const parsedFenced = parseJoinMark(fenced)
check(parsedFenced.score === null && parsedFenced.text === fenced, 'marker in a fenced code block is not a directive')
const leading = parseJoinMark('   [[join:2]]  \n想接一句')
check(leading.score === 2 && leading.text === '想接一句', 'leading whitespace is still the protocol position')

console.log(failures.length === 0 ? 'ALL PASS' : failures.length + ' FAILED')
process.exit(failures.length === 0 ? 0 : 1)
