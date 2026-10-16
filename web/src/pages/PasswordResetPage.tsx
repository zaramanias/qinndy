import { VerificationFlow } from '../components/auth/VerificationFlow'
export function PasswordResetPage(props: { demo?: boolean; onBack: () => void; onComplete: (email: string, message: string) => void }) {
  return <VerificationFlow registration={false} {...props} />
}
