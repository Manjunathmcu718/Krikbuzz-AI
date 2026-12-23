import { createRoot } from 'react-dom/client'
import './styles.css'

function App() {
  return (
    <main className="grid min-h-screen place-items-center bg-slate-950 px-6 text-white">
      <section>
        <p className="text-sm font-semibold uppercase tracking-widest text-emerald-400">
          Cricket match centre
        </p>
        <h1 className="my-4 text-5xl font-bold tracking-tight">Krikbuzz Live</h1>
        <p className="text-slate-300">The live scorecard is coming soon.</p>
        <a className="mt-6 inline-block text-emerald-300 underline" href="/api/matches">
          View match data
        </a>
      </section>
    </main>
  )
}

createRoot(document.getElementById('root')).render(<App />)
