package auth

type Claims struct {
	Subject string
}

func ValidateSession(token string) (*Claims, error) {
	return verifier.Verify(token)
}
