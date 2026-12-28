function duration(seconds) {
  const minutes = Math.floor(seconds / 60)
  return [minutes && minutes + ' 分钟', seconds % 60 && seconds % 60 + ' 秒'].filter(Boolean).join(' ') || '0 秒'
}

export function timeline(snapshot) {
  const tasks = [...(snapshot?.plan?.tasks || [])].sort((a, b) => a.start_seconds - b.start_seconds)
  if (!tasks.length) return { rows: [] }
  const first = tasks[0].start_seconds
  const last = Math.max(...tasks.map(t => t.end_seconds))
  const origin = Date.parse(snapshot.origin)
  const scheduled = snapshot.request?.target_finish_seconds != null && Number.isFinite(origin)
  const pad = n => String(n).padStart(2, '0')
  function label(offset) {
    if (!scheduled) return offset === first ? '开工' : '开工后 ' + duration(offset - first)
    const date = new Date(origin + offset * 1000)
    return `${date.getMonth() + 1}月${date.getDate()}日 ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
  }
  const templates = new Map(snapshot.request.tasks.map(t => [t.id, t]))
  const rows = tasks.map(t => {
    const task = templates.get(t.task_id)
    return { ...t, name: task?.name || t.name, notes: task?.notes, recipe: snapshot.recipes?.[task?.recipe_id],
      start: label(t.start_seconds), end: label(t.end_seconds), duration: duration(t.end_seconds - t.start_seconds) }
  })
  const i = rows.findIndex((row, index) => rows[index + 1]?.start_seconds < row.end_seconds)
  return { rows, first: rows[0], finish: label(last), duration: duration(last - first),
    parallel: i < 0 ? null : [rows[i], rows[i + 1]] }
}
