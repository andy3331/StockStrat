export function SectionHeader({
  eyebrow,
  title,
  description,
}: {
  eyebrow: string;
  title: string;
  description: string;
}) {
  return (
    <div className="mb-1">
      <div className="flex items-center gap-2">
        <span className="text-2xs font-medium uppercase tracking-wider text-accent">{eyebrow}</span>
        <span className="h-px flex-1 bg-line" />
      </div>
      <h2 className="mt-2 text-lg font-semibold text-white">{title}</h2>
      <p className="mt-1 max-w-2xl text-sm text-muted">{description}</p>
    </div>
  );
}
