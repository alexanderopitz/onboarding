# Password Pusher bootstrap for the JML lab (idempotent, runs via `rails runner`).
#
# Creates the technical account the AD API uses to create one-time links and
# sets its API token from .env (PWPUSH_API_TOKEN). Password Pusher only stores
# a SHA-256 digest of the token. Nobody logs in to this account: logins,
# sign-ups and anonymous pushes are disabled, so ONLY the AD API can create links.
# It also completes the "first run" setup (which needs at least one user).

token = ENV.fetch('PWPUSH_API_TOKEN') { abort '[pwpush-bootstrap] PWPUSH_API_TOKEN is missing' }
abort '[pwpush-bootstrap] PWPUSH_API_TOKEN is too short' if token.length < 24

email = 'jml-automation@lab.internal'
user = User.find_by(email: email) || User.new(email: email, password: SecureRandom.base58(40), admin: false)
user.authentication_token = token
user.save!
puts "[pwpush-bootstrap] Service account #{email} ready (API token set)."
