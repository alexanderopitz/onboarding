# Zammad-Bootstrap fuer das JML-Lab (idempotent).
# Laeuft einmalig per `rails r` im Container "zammad-bootstrap":
#   * schliesst den Setup-Wizard ab (Admin-Konto, Systemname, URL)
#   * legt Gruppe "IT-Onboarding" an
#   * legt einen technischen Agenten "n8n" mit minimalen Rechten an
#   * hinterlegt den API-Token aus .env (ZAMMAD_API_TOKEN) fuer diesen Agenten
#
# Lab-Hinweis: Admin-Passwort und Token kommen aus der .env.

def env!(key)
  ENV.fetch(key) { abort "[zammad-bootstrap] #{key} fehlt" }
end

admin_email    = env!('ZAMMAD_ADMIN_EMAIL')
admin_password = env!('ZAMMAD_ADMIN_PASSWORD')
api_token      = env!('ZAMMAD_API_TOKEN')
group_name     = ENV.fetch('ZAMMAD_GROUP', 'IT-Onboarding')
fqdn           = ENV.fetch('ZAMMAD_PUBLIC_HOST', 'localhost:8080')

abort '[zammad-bootstrap] ZAMMAD_API_TOKEN zu kurz' if api_token.length < 24

UserInfo.current_user_id = 1

Setting.set('product_name', 'JML-Lab Helpdesk')
Setting.set('organization', 'JML-Lab')
Setting.set('fqdn', fqdn)
Setting.set('http_type', 'http')
Setting.set('api_token_access', true)
Setting.set('system_init_done', true)

group = Group.find_by(name: group_name) || Group.create!(name: group_name, active: true,
                                                         note: 'Joiner/Mover/Leaver-Tickets aus n8n')

admin = User.find_by(email: admin_email.downcase)
unless admin
  admin = User.create!(
    login: admin_email, email: admin_email, firstname: 'Lab', lastname: 'Admin',
    password: admin_password, active: true, roles: Role.where(name: %w[Admin Agent])
  )
  puts "[zammad-bootstrap] Admin angelegt: #{admin_email}"
end
admin.group_names_access_map = { group_name => 'full', 'Users' => 'full' }
admin.save!

# Technischer Benutzer fuer n8n: nur Agent, nur Zugriff auf die JML-Gruppe
# (Least Privilege - kein Admin-Token in der Automation)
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
# Vorgegebenen Token-Wert setzen (bypasst den Zufallsgenerator des Modells)
token.update_column(:token, api_token)

puts "[zammad-bootstrap] Gruppe '#{group_name}', Service-Agent und API-Token bereit."
