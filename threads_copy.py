"""Threads copy consists of a question and one direct answer."""
import re


LIMIT = 500
ANSWER_HINT = 'Ответ — в первом комментарии.'
SEPARATOR = re.compile(r'\r?\n[^\S\r\n]*\r?\n')
SENTENCES = re.compile(r'(?<=[.!?…])\s+|(?<=[.!?…][»”"])\s+')


def blocks(text):
    return [block.strip() for block in SEPARATOR.split(text) if block.strip()]


def parts(text):
    entries = blocks(text)
    if (len(entries) != 2 or '?' not in entries[0] or
            any(len(entry) > LIMIT or re.match(r'^\d+\s*/\s*\d+\b', entry) for entry in entries)):
        raise ValueError('Для Threads нужны пост с вопросом и один ответ до 500 знаков каждый, разделённые пустой строкой.')
    return entries


def compose(question, answer):
    question = question.strip().removesuffix(ANSWER_HINT).rstrip()
    text = f'{question}\n{ANSWER_HINT}\n\n{answer.strip()}'
    parts(text)
    return text


def from_material(title, paragraphs):
    sentences = [sentence for paragraph in paragraphs
                 for sentence in SENTENCES.split(' '.join(paragraph.split())) if sentence]
    for index, question in enumerate(sentences[:4]):
        if not question.endswith(('?', '?»', '?”', '?"')) or len(question) > 240:
            continue
        if index and '?' not in sentences[index - 1] and len(question) + len(sentences[index - 1]) < 300:
            question = sentences[index - 1] + '\n' + question
        reply = []
        for sentence in sentences[index + 1:]:
            if '?' in sentence or len(' '.join([*reply, sentence])) > LIMIT:
                break
            reply.append(sentence)
        if reply:
            return compose(question, ' '.join(reply))
        return question
    # Topic-only drafts and source text without a clear question need editorial input.
    return title


def preview(text):
    return '\n\n'.join(f'{label}\n{entry}' for label, entry in zip(
        ['Пост · вопрос', 'Комментарий · ответ'], parts(text)))
