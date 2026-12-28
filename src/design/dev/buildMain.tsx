// Dev-only: open /dev-build.html on `npm run dev`. Not part of the production build.
import { createRoot } from 'react-dom/client'
import '@fontsource/inter/400.css'
import '@fontsource/inter/500.css'
import '@fontsource/inter/600.css'
import '@fontsource/inter/700.css'
import '@fontsource/jetbrains-mono/500.css'
import '@fontsource/jetbrains-mono/600.css'
import '@fontsource/poppins/600.css'
import 'material-symbols/outlined.css'
import '../tokens.css'
import '../components.css'
import '../ui.css'
import { TooltipHost } from '../Tooltip'
import BuildPage from './BuildPage'

createRoot(document.getElementById('root')!).render(<><BuildPage /><TooltipHost /></>)
