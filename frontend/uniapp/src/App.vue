<script>
export default { onLaunch() {} }
</script>

<style>
page {
  background: #f8f5ed;
  color: #172f24;
  font: 16px/1.55 -apple-system, BlinkMacSystemFont, 'PingFang SC', 'Microsoft YaHei', sans-serif;
}
button { border-radius: 26rpx; font-size: 16px; font-weight: 600; color: #184c35; }
button::after { border: none; }
.page { padding: 24rpx 32rpx calc(64rpx + env(safe-area-inset-bottom)); overflow-wrap: anywhere; }
.page.with-dock { padding-bottom: calc(168rpx + env(safe-area-inset-bottom)); }
.title, .section, .caption, .subtitle, .eyebrow, .error { display: block; }
.title { font-size: 50rpx; font-weight: 750; line-height: 1.32; margin: 8rpx 0 14rpx; letter-spacing: 1rpx; }
.section { font-size: 36rpx; font-weight: 700; margin: 38rpx 0 18rpx; }
.card > .section:first-child { margin-top: 0; }
.caption { font-size: 17px; font-weight: 650; line-height: 1.45; }
.eyebrow { color: #a33d1e; font-size: 13px; font-weight: 650; letter-spacing: 2rpx; }
.muted, .subtitle { color: #586b5b; font-size: 13px; line-height: 1.65; }
.subtitle { font-size: 14px; }
.card { display: block; background: #fffefa; border: 1px solid #e1e3d5; border-radius: 32rpx; padding: 26rpx; margin: 22rpx 0; }
.card.row, .row { display: flex; align-items: center; justify-content: space-between; gap: 16rpx; }
.grow { flex: 1; min-width: 0; }
.forest { color: #fffef6; background: linear-gradient(115deg, #133f2e, #20583e); border-radius: 38rpx; padding: 32rpx; }
.forest .subtitle, .forest .muted, .forest .eyebrow { color: #e1eccb; }
.field { display: block; margin: 22rpx 0; font-size: 14px; font-weight: 550; }
.input, .textarea { display: block; width: 100%; box-sizing: border-box; margin-top: 10rpx; background: #fbfaf4; border: 1px solid #d7decc; border-radius: 20rpx; padding: 20rpx; font-size: 15px; font-weight: 400; color: #172f24; }
.input { height: 92rpx; min-height: 44px; padding: 0 22rpx; line-height: 1.5; }
.textarea { height: 240rpx; min-height: 100px; line-height: 1.6; }
.primary, .secondary, .text-action { padding: 22rpx 24rpx; margin: 20rpx 0 0; line-height: 1.45; min-height: 44px; box-sizing: border-box; }
.primary { background: #bf4622; color: #fff; font-size: 17px; font-weight: 650; }
.secondary { background: #e4edd9; color: #184c35; }
.text-action { background: transparent; color: #184c35; margin: 0; font-size: 14px; }
.primary[disabled], .secondary[disabled] { color: #667364; background: #e4e6de; }
.danger { color: #a13a22; }
.link { color: #226043; font-size: 14px; font-weight: 600; }
.chip { padding: 12rpx 22rpx; border-radius: 40rpx; background: #e8eedf; color: #28543a; margin: 8rpx 8rpx 0 0; display: inline-block; font-size: 14px; line-height: 1.6; box-sizing: border-box; max-width: 100%; }
.chip.active { background: #184c35; color: #fff; }
.error { color: #a0371c; background: #fcefdf; border-radius: 18rpx; font-size: 14px; margin: 16rpx 0; padding: 18rpx 22rpx; }
.bottom-space { height: 100rpx; }
.dock {
  position: fixed; left: 0; right: 0; bottom: 0; z-index: 5;
  padding: 18rpx 32rpx calc(18rpx + env(safe-area-inset-bottom));
  border-top: 1px solid #e1e3d5; background: #fffefa;
  box-shadow: 0 -8rpx 28rpx rgba(50,61,38,.045);
}
.dock.tab-dock { bottom: var(--window-bottom, 0px); padding-bottom: 18rpx; }
.dock .primary { margin-top: 0; }
.split-actions { display: flex; gap: 16rpx; align-items: stretch; }
.split-actions .secondary, .split-actions .text-action { flex: 1; min-width: 0; font-size: 14px; padding-left: 6rpx; padding-right: 6rpx; }
.thumb { flex: none; width: 112rpx; height: 104rpx; }
.rule-row { padding: 20rpx 0; border-top: 1px solid #e8e8de; }
.rule-row:first-child { border-top: 0; }
@media (max-width: 350px) {
  .page { padding-left: 24rpx; padding-right: 24rpx; }
  .card { padding: 22rpx; }
  .title { font-size: 23px; }
  .section { font-size: 17px; }
  .chip { font-size: 13px; }
}
</style>
