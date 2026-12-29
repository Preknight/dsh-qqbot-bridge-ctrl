"""Tolerant [[join:N]] parsing/cleanup: malformed closers must never leak to QQ."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path('.').resolve()))
import main as M  # noqa: E402


def main():
    failures = 0
    cases = [
        ('[[join:2]]', 2),
        ('[[join: 2)]]', 2),
        ('[[join:2)]', 2),
        ('[[join：2）]]', 2),
        ('[[join 2]]', 2),
        ('[[join:2]', 2),
        ('[[join:2))]]', 2),
        ('[[JOIN: 0 ]]', 0),
    ]
    for raw, score in cases:
        match = M.JOIN_MARK_RE.search(raw)
        ok = match is not None and int(match.group(1)) == score
        print(('ok   ' if ok else 'FAIL ') + f'解析 {raw} -> {score}')
        failures += 0 if ok else 1

    clean_cases = [
        ('[[join:2)]]' + chr(10) + '你好', '你好'),
        ('[[join: 2)]' + chr(10) + '你好', '你好'),
        ('[[join：2）]]' + chr(10) + '你好', '你好'),
        ('[[join:2]]' + chr(10) + '第二行', '第二行'),
        ('[[join:2' + chr(10) + '缺括号也要藏', '缺括号也要藏'),
        # 只有协议位置的标记才生效；正文里引用的字面标记原样保留
        ('看正文 [[join:2)]] 后面', '看正文 [[join:2)]] 后面'),
    ]
    for raw, expected in clean_cases:
        out = M.clean_marks(raw).strip()
        ok = out == expected
        print(('ok   ' if ok else 'FAIL ') + f'清洗 {raw!r} -> {out!r}')
        failures += 0 if ok else 1

    normal = '正常聊天提到 join 不是标记 [[not_a_mark]]'
    ok = M.clean_marks(normal) == normal and M.JOIN_MARK_RE.search(normal) is None
    print(('ok   ' if ok else 'FAIL ') + '普通文本不被误删')
    failures += 0 if ok else 1

    bad = '[[join:5]]'
    ok = M.JOIN_MARK_RE.search(bad) is None
    print(('ok   ' if ok else 'FAIL ') + '越界分数不匹配')
    failures += 0 if ok else 1

    score, body, malformed = M.extract_protocol_join('  [[join:2)]]\n想接一句')
    ok = score == 2 and body == '想接一句' and malformed is False
    print(('ok   ' if ok else 'FAIL ') + '协议开头（允许前导空白）才解析')
    failures += 0 if ok else 1

    inline = '正文里举例 [[join:2]] 不是指令'
    score, body, malformed = M.extract_protocol_join(inline)
    ok = score is None and body == inline and malformed is False
    print(('ok   ' if ok else 'FAIL ') + '正文中间的 join 字面量不解析')
    failures += 0 if ok else 1

    print('ALL PASS' if failures == 0 else f'{failures} FAILED')
    return 0 if failures == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
