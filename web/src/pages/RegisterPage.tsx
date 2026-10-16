import { VerificationFlow } from '../components/auth/VerificationFlow'
export function RegisterPage(props: { demo?: boolean; onBack: () => void; onComplete: (email: string, message: string) => void }) {
  return <VerificationFlow registration {...props} />
}
