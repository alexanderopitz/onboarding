# Zammad bootstrap for the JML lab (idempotent).
# Runs once via `rails r` in the "zammad-bootstrap" container:
#   * completes the setup wizard (admin account, system name, URL)
#   * creates the groups "IT-Onboarding", "IT-Approvals" and "IT-Security"
#   * creates a technical agent "n8n-automation" with minimal permissions
#   * stores the API token from .env (ZAMMAD_API_TOKEN) for that agent
#   * four-eyes approvals: ticket states "approved"/"rejected", a webhook to
#     n8n and a trigger that calls it when an approver sets one of these states
#
# Lab note: admin password and tokens come from .env.

def env!(key)
  ENV.fetch(key) { abort "[zammad-bootstrap] #{key} is missing" }
end

admin_email    = env!('ZAMMAD_ADMIN_EMAIL')
admin_password = env!('ZAMMAD_ADMIN_PASSWORD')
api_token      = env!('ZAMMAD_API_TOKEN')
webhook_token  = env!('ZAMMAD_WEBHOOK_TOKEN')
group_name     = ENV.fetch('ZAMMAD_GROUP', 'IT-Onboarding')
approval_group = 'IT-Approvals'
security_group = 'IT-Security'
fqdn           = ENV.fetch('ZAMMAD_PUBLIC_HOST', 'localhost:8080')
approval_url   = ENV.fetch('N8N_APPROVAL_WEBHOOK', 'http://n8n:5678/webhook/jml/approval')

abort '[zammad-bootstrap] ZAMMAD_API_TOKEN is too short' if api_token.length < 24
abort '[zammad-bootstrap] ZAMMAD_WEBHOOK_TOKEN is too short' if webhook_token.length < 24

UserInfo.current_user_id = 1

Setting.set('product_name', 'JML Lab Helpdesk')
Setting.set('organization', 'JML Lab')
Setting.set('fqdn', fqdn)
Setting.set('http_type', 'http')
Setting.set('api_token_access', true)
Setting.set('system_init_done', true)

notes = {
  group_name     => 'Joiner/mover/leaver tickets from n8n',
  approval_group => 'Four-eyes approvals for privileged groups (set state approved/rejected)',
  security_group => 'Detection alerts (identity changes outside the JML workflow)',
}
notes.each do |name, note|
  Group.find_by(name: name) || Group.create!(name: name, active: true, note: note)
end

admin = User.find_by(email: admin_email.downcase)
unless admin
  admin = User.create!(
    login: admin_email, email: admin_email, firstname: 'Lab', lastname: 'Admin',
    password: admin_password, active: true, roles: Role.where(name: %w[Admin Agent])
  )
  puts "[zammad-bootstrap] Admin created: #{admin_email}"
end
admin.group_names_access_map = notes.keys.index_with { 'full' }.merge('Users' => 'full')
admin.save!

# Technical user for n8n: agent only (least privilege - no admin token in the automation).
# In IT-Approvals it may only CREATE and READ tickets, so it can never approve its
# own requests (the approval workflow also rejects decisions made by this account).
svc_email = 'n8n-automation@lab.internal'
svc = User.find_by(email: svc_email) || User.create!(
  login: svc_email, email: svc_email, firstname: 'n8n', lastname: 'Automation',
  password: SecureRandom.base58(32), active: true, roles: Role.where(name: 'Agent')
)
svc.group_names_access_map = { group_name => 'full', security_group => 'full', approval_group => %w[create read] }
svc.save!

Token.where(user_id: svc.id, name: 'n8n-jml').destroy_all
token = Token.create!(
  action: 'api', persistent: true, user_id: svc.id, name: 'n8n-jml',
  preferences: { permission: %w[ticket.agent] }
)
# Set the predefined token value (bypasses the model's random generator)
token.update_column(:token, api_token)

# --- Four-eyes approval -------------------------------------------------------
closed = Ticket::StateType.find_by(name: 'closed')
states = %w[approved rejected].map do |name|
  Ticket::State.find_by(name: name) ||
    Ticket::State.create!(name: name, state_type: closed, active: true, ignore_escalation: true,
                          note: 'JML four-eyes decision')
end

webhook = Webhook.find_by(name: 'n8n JML approval') || Webhook.new(name: 'n8n JML approval')
webhook.update!(endpoint: approval_url, http_method: 'post', ssl_verify: false,
                bearer_token: webhook_token, active: true,
                note: 'Calls the n8n workflow "JML - Access Approval"')

trigger = Trigger.find_by(name: 'JML: approval decision -> n8n') || Trigger.new(name: 'JML: approval decision -> n8n')
trigger.update!(
  activator: 'action', execution_condition_mode: 'selective', active: true,
  condition: {
    'ticket.action'   => { 'operator' => 'is', 'value' => 'update' },
    'ticket.group_id' => { 'operator' => 'is', 'value' => [Group.find_by(name: approval_group).id.to_s] },
    'ticket.state_id' => { 'operator' => 'is', 'value' => states.map { |s| s.id.to_s } },
  },
  perform: { 'notification.webhook' => { 'webhook_id' => webhook.id.to_s } },
  note: 'Four-eyes principle: an approver decides, n8n grants the privileged group'
)

puts "[zammad-bootstrap] Groups, service agent, API token and approval trigger ready."
