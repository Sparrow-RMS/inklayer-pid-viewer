// Dev-only review page for the shared pieces: open /dev-components.html on `npm run dev`. Not part of the production build
// (vite builds index.html only), and nothing imports it.
import { createRoot } from 'react-dom/client'
import '@fontsource/inter/400.css'
import '@fontsource/inter/500.css'
import '@fontsource/inter/600.css'
import '@fontsource/inter/700.css'
import '@fontsource/jetbrains-mono/500.css'
import '@fontsource/jetbrains-mono/600.css'
import '@fontsource/poppins/600.css'
import '../tokens.css'
import '../ui.css'
import ComponentsPage from './ComponentsPage'

createRoot(document.getElementById('root')!).render(<ComponentsPage />)
