// Generic utensils cover recipes that have no matching ingredient illustration.
export function dishArt(name = '') {
  if (/汤|羹|冬瓜|海带/.test(name)) return 'soup'
  if (/炒蛋|炒鸡蛋|蛋炒|煎蛋/.test(name)) return 'eggs'
  if (/番茄|西红柿|鸡蛋/.test(name)) return 'tomato'
  if (/白菜|生菜|青菜|菜心|油麦|时蔬|空心菜|菠菜/.test(name)) return 'greens'
  if (/饭|米|粥/.test(name)) return 'rice'
  if (/沙拉|蔬菜|凉拌/.test(name)) return 'basket'
  return 'pot'
}
