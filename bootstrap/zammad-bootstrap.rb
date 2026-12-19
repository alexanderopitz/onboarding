# Zammad bootstrap for the JML lab (idempotent).
# Runs once via `rails r` in the "zammad-bootstrap" container:
#   * completes the setup wizard (admin account, system name, URL)
#   * creates the group "IT-Onboarding"
#   * creates a technical agent "n8n-automation" with minimal permissions
#   * stores the API token from .env (ZAMMAD_API_TOKEN) for that agent
#
# Lab note: admin password and token come from .env.

def env!(key)
  ENV.fetch(key) { abort "[zammad-bootstrap] #{key} is missing" }
end

admin_email    = env!('ZAMMAD_ADMIN_EMAIL')
admin_password = env!('ZAMMAD_ADMIN_PASSWORD')
api_token      = env!('ZAMMAD_API_TOKEN')
group_name     = ENV.fetch('ZAMMAD_GROUP', 'IT-Onboarding')
fqdn           = ENV.fetch('ZAMMAD_PUBLIC_HOST', 'localhost:8080')

abort '[zammad-bootstrap] ZAMMAD_API_TOKEN is too short' if api_token.length < 24

UserInfo.current_user_id = 1

Setting.set('product_name', 'JML Lab Helpdesk')
Setting.set('organization', 'JML Lab')
Setting.set('fqdn', fqdn)
Setting.set('http_type', 'http')
Setting.set('api_token_access', true)
Setting.set('system_init_done', true)

group = Group.find_by(name: group_name) || Group.create!(name: group_name, active: true,
                                                         note: 'Joiner/mover/leaver tickets from n8n')

admin = User.find_by(email: admin_email.downcase)
unless admin
  admin = User.create!(
    login: admin_email, email: admin_email, firstname: 'Lab', lastname: 'Admin',
    password: admin_password, active: true, roles: Role.where(name: %w[Admin Agent])
  )
  puts "[zammad-bootstrap] Admin created: #{admin_email}"
end
admin.group_names_access_map = { group_name => 'full', 'Users' => 'full' }
admin.save!

# Technical user for n8n: agent only, access to the JML group only
# (least privilege - no admin token in the automation)
svc_email = 'n8n-automation@lab.internal'
svc = User.find_by(email: svc_email) || User.create!(
  login: svc_email, email: svc_email, firstname: 'n8n', lastname: 'Automation',
  password: SecureRandom.base58(32), active: true, roles: Role.where(name: 'Agent')
)
svc.group_names_access_map = { group_name => 'full' }
svc.save!

Token.where(user_id: svc.id, name: 'n8n-jml').destroy_all
token = Token.create!(
  action: 'api', persistent: true, user_id: svc.id, name: 'n8n-jml',
  preferences: { permission: %w[ticket.agent] }
)
# Set the predefined token value (bypasses the model's random generator)
token.update_column(:token, api_token)

puts "[zammad-bootstrap] Group '#{group_name}', service agent and API token ready."
