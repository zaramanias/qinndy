const paths = {
  assistant: 'm12 3 2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5Z',
  home: 'M3 10 12 3l9 7v11h-6v-8H9v8H3Z', wallet: 'M3 5h18v15H3ZM3 9h18M16 14h2',
  chart: 'M3 3v18h18M7 16l4-6 4 4 5-7', receipt: 'M5 3l2 1 2-1 3 1 3-1 2 1 2-1v18l-3-1-4 1-4-1-3 1ZM8 8h8M8 12h8M8 16h5',
  bell: 'M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9M10 21h4', arrow: 'M5 12h14M13 6l6 6-6 6', down: 'm6 9 6 6 6-6',
  groceries: 'M3 9h18l-2 12H5ZM7 9l5-7 5 7M9 13v4M15 13v4', restaurants: 'M4 3v6q0 3 3 3V3M7 12v9M19 21V3q-6 4-4 10h4',
  beauty: 'M12 21C1 18 2 8 2 8q6 0 10 6Q16 8 22 8s1 10-10 13ZM12 14Q5 7 12 2q7 5 0 12', sports: 'M3 8v8M7 5v14M7 12h10M17 5v14M21 8v8',
  books: 'M12 5Q6 2 2 4v16q5-2 10 1 5-3 10-1V4q-4-2-10 1ZM12 5v16', furniture: 'M5 12V5q7-4 14 0v7M3 10v9h18v-9M3 15h18M5 19v3M19 19v3',
  clothing: 'm8 3-6 4 3 5 3-2v11h8V10l3 2 3-5-6-4q-4 4-8 0', transport: 'm4 10 2-6h12l2 6M3 10h18v9H3ZM6 19v2M18 19v2M6 14h2M16 14h2',
  subscriptions: 'M4 7h16v14H4ZM7 4h10M10 11l5 3-5 3Z', travel: 'm2 13 8-3V4q2-4 4 0v6l8 3v3l-8-2v5l3 2H7l3-2v-5l-8 2Z',
  education: 'm2 8 10-5 10 5-10 5ZM6 10v7q6 5 12 0v-7M22 8v9', school: 'M6 7h12q3 1 3 5v9H3v-9q0-4 3-5ZM8 7V3h8v4M7 14h10v7M9 10h6',
  child: 'M4 9a8 8 0 1 1 0 6q-5-3 0-6M9 11h.1M15 11h.1M8 16q4 4 8 0M12 3q-3 4 2 4', gifts: 'M3 8h18v5H3ZM5 13v8h14v-8M12 8v13M12 8Q1 8 6 3q4-2 6 5 2-7 6-5 5 5-6 5',
  work: 'M3 7h18v14H3ZM8 7V3h8v4M3 12q9 5 18 0M10 13h4', health: 'M12 22S1 16 3 7q3-7 9-2 6-5 9 2 2 9-9 15M8 12h8M12 8v8',
  pets: 'M8 13q4-5 8 0l4 6q0 4-8 1-8 3-8-1ZM5 5v3M10 2v4M15 2v4M20 5v3', electronics: 'M3 3h16v12H3ZM7 19h7M10 15v4M17 10h6v12h-6Z', other: 'M5 12h.1M12 12h.1M19 12h.1',
} as const
export type IconName = keyof typeof paths
export function Icon({ name, size = 22 }: { name: IconName; size?: number }) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[name]} /></svg>
}
