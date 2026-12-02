export default function GlobalLoading() {
  return (
    <div className="space-y-4 py-2" aria-busy="true" aria-label="正在加载工作台页面">
      <div className="glass-card p-5">
        <div className="glacier-skeleton h-6 w-52 rounded-control" />
        <div className="glacier-skeleton mt-2.5 h-4 w-96 max-w-full rounded-control" />
      </div>
      <div className="grid grid-cols-1 gap-3.5 lg:grid-cols-12">
        <div className="glass-card min-h-[240px] p-4 lg:col-span-7">
          <div className="glacier-skeleton h-5 w-40 rounded-control" />
          <div className="glacier-skeleton mt-4 h-36 w-full rounded-subcard" />
        </div>
        <div className="glass-card min-h-[240px] p-4 lg:col-span-5">
          <div className="glacier-skeleton h-5 w-36 rounded-control" />
          <div className="glacier-skeleton mt-4 h-36 w-full rounded-subcard" />
        </div>
      </div>
    </div>
  );
}
