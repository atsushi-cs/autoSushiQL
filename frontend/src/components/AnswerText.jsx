// The two kinds of Markdown models use most inside a line: **bold** and `code`.
// Everything else, line breaks and lists included, already reads fine as plain text.
// A ``` block is matched only so that the SQL inside it is left exactly as written.
const MARKED = /(```[\s\S]*?(?:```|$)|\*\*[^\s*](?:[^*\n]*[^\s*])?\*\*|(?<!`)`[^`\n]+`(?!`))/

export default function AnswerText({ text }) {
  return (
    <div className="msg-answer">
      {text.split(MARKED).map((part, i) => {
        if (i % 2 === 0 || part.startsWith('```')) return part // split() puts the matches at odd positions
        return part.startsWith('**')
          ? <strong key={i}>{part.slice(2, -2)}</strong>
          : <code key={i}>{part.slice(1, -1)}</code>
      })}
    </div>
  )
}
