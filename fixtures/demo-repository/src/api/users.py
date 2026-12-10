class UserStore:
    def find_by_email(self, email: str):
        """Return a matching user record from the configured store."""
        raise NotImplementedError
