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
    return { ...t, name: task?.name || t.name, notes: task?.notes, recipe_id: task?.recipe_id ?? t.recipe_id,
      recipe: snapshot.recipes?.[task?.recipe_id ?? t.recipe_id], attention: task?.attention_type,
      start: label(t.start_seconds), end: label(t.end_seconds), duration: duration(t.end_seconds - t.start_seconds) }
  })
  const i = rows.findIndex((row, index) => rows[index + 1]?.start_seconds < row.end_seconds)
  return { rows, first: rows[0], finish: label(last), duration: duration(last - first),
    parallel: i < 0 ? null : [rows[i], rows[i + 1]] }
}

// Use a common time scale across dishes. Concurrent steps of one dish use separate tracks.
export function scheduleChart(rows) {
  if (!rows.length) return []
  const start = Math.min(...rows.map(row => row.start_seconds))
  const span = Math.max(1, Math.max(...rows.map(row => row.end_seconds)) - start)
  const groups = new Map()
  for (const row of [...rows].sort((a, b) => a.start_seconds - b.start_seconds)) {
    const id = row.recipe_id ?? row.recipe ?? 'meal'
    if (!groups.has(id)) groups.set(id, { id, name: row.recipe || '烹饪步骤', tracks: [] })
    const tracks = groups.get(id).tracks
    let track = tracks.find(item => item.end <= row.start_seconds)
    if (!track) {
      track = { id: row.task_id, bars: [] }
      tracks.push(track)
    }
    track.end = row.end_seconds
    track.bars.push({
      id: row.task_id,
      waiting: row.attention === 'passive',
      left: (row.start_seconds - start) / span * 100 + '%',
      width: (row.end_seconds - row.start_seconds) / span * 100 + '%'
    })
  }
  return [...groups.values()]
}
