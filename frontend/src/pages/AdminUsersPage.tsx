import { useEffect, useState } from 'react';
import { useUser } from '../context/UserContext';
import {
  listUsers,
  createUser,
  activateUser,
  deactivateUser,
  promoteUser,
  demoteUser,
  deactivateAllNonAdminUsers,
  denyUser,
  deleteUser,
  getDeletionPreview,
} from '../api/users';
import type { User } from '../types';
import { deactivateAllConfirmText, deactivateConfirmText } from '../utils/deactivationWarnings';
import { deleteConfirmText } from '../utils/memberDeletion';
import { Badge, BackButton, Button, Card, Divider, EmptyState, Loading, Section, TextField, useToast } from '../ui';

const styles = {
  row: {
    display: 'flex',
    alignItems: 'center' as const,
    padding: '12px 16px',
    gap: '8px',
  },
  name: {
    flex: 1,
    fontSize: '15px',
    fontWeight: 500,
    minWidth: 0,
  },
  meta: {
    fontSize: '12px',
    color: 'var(--hint)',
    marginTop: '2px',
  },
};

export default function AdminUsersPage() {
  const { user: currentUser } = useUser();
  const [users, setUsers] = useState<User[]>([]);
  const [loading, setLoading] = useState(true);
  const showToast = useToast();

  // Add user form
  const [telegramId, setTelegramId] = useState('');
  const [firstName, setFirstName] = useState('');
  const [adding, setAdding] = useState(false);

  const fetchUsers = async () => {
    try {
      const u = await listUsers();
      setUsers(u);
    } catch (e) {
      console.error(e);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchUsers();
  }, []);


  const handleAddUser = async () => {
    if (!telegramId || !firstName) return;
    setAdding(true);
    try {
      await createUser({
        telegram_id: parseInt(telegramId, 10),
        first_name: firstName,
      });
      setTelegramId('');
      setFirstName('');
      showToast('User added');
      fetchUsers();
    } catch (e) {
      showToast(e instanceof Error ? e.message : 'Failed to add user');
    } finally {
      setAdding(false);
    }
  };

  const handleToggleActive = async (u: User) => {
    if (u.is_active) {
      const warning = deactivateConfirmText(u);
      if (warning && !confirm(warning)) return;
    }
    try {
      if (u.is_active) {
        await deactivateUser(u.id);
        showToast(`${u.first_name} deactivated`);
      } else {
        await activateUser(u.id);
        showToast(`${u.first_name} ${u.approved_at ? 'reactivated' : 'approved'}`);
      }
      fetchUsers();
    } catch (e) {
      showToast(e instanceof Error ? e.message : 'Failed');
    }
  };

  const handleToggleAdmin = async (u: User) => {
    try {
      if (u.is_admin) {
        await demoteUser(u.id);
        showToast(`${u.first_name} demoted`);
      } else {
        await promoteUser(u.id);
        showToast(`${u.first_name} promoted to admin`);
      }
      fetchUsers();
    } catch (e) {
      showToast(e instanceof Error ? e.message : 'Failed');
    }
  };

  const handleDeactivateAll = async () => {
    if (!confirm(deactivateAllConfirmText(users))) return;
    try {
      const result = await deactivateAllNonAdminUsers();
      showToast(`${result.deactivated} users deactivated`);
      fetchUsers();
    } catch (e) {
      showToast(e instanceof Error ? e.message : 'Failed');
    }
  };

  const handleDenyUser = async (u: User) => {
    if (!confirm(`Deny access for ${u.first_name}? This will permanently remove them from the system.`)) return;
    try {
      await denyUser(u.id);
      showToast(`${u.first_name} denied`);
      fetchUsers();
    } catch (e) {
      showToast(e instanceof Error ? e.message : 'Failed');
    }
  };

  const handleDeleteUser = async (u: User) => {
    try {
      const preview = await getDeletionPreview(u.id);
      if (preview.blockers.length > 0) {
        showToast(`Can't delete ${u.first_name}: ${preview.blockers.join('; ')}`);
        return;
      }
      if (!confirm(deleteConfirmText(u, preview))) return;
      await deleteUser(u.id);
      showToast(`${u.first_name} deleted`);
      fetchUsers();
    } catch (e) {
      showToast(e instanceof Error ? e.message : 'Failed');
    }
  };

  if (!currentUser?.is_admin) {
    return <EmptyState>Admin access required.</EmptyState>;
  }

  if (loading) {
    return <Loading />;
  }

  const activeUsers = users.filter((u) => u.is_active);
  // Never approved: a new registration. Approved before: a deactivated member,
  // whose history must be kept (Deny would hard-delete the row).
  const pendingUsers = users.filter((u) => !u.is_active && !u.approved_at);
  const deactivatedUsers = users.filter((u) => !u.is_active && u.approved_at);

  return (
    <div>
      <BackButton />
      <Section title="Add user">
        <Card padded style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
          <TextField
            type="number"
            placeholder="Telegram ID"
            value={telegramId}
            onChange={(e) => setTelegramId(e.target.value)}
          />
          <TextField
            type="text"
            placeholder="First name"
            value={firstName}
            onChange={(e) => setFirstName(e.target.value)}
          />
          <Button onClick={handleAddUser} disabled={!telegramId || !firstName || adding}>
            {adding ? 'Adding...' : 'Add User'}
          </Button>
        </Card>
      </Section>

      <Section title={`Active users (${activeUsers.length})`}>
        <Card>
          {activeUsers.map((u, i) => (
            <div key={u.id}>
              {i > 0 && <Divider />}
              <div style={styles.row}>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div style={styles.name}>
                    {u.first_name}
                    {u.username ? ` (@${u.username})` : ''}
                  </div>
                  <div style={styles.meta}>ID: {u.telegram_id}</div>
                </div>
                {u.is_admin && (
                  <Badge>Admin</Badge>
                )}
                {u.id !== currentUser.id && (
                  <>
                    <Button size="xs" variant="secondary" onClick={() => handleToggleAdmin(u)}>
{u.is_admin ? 'Demote' : 'Promote'}
</Button>
                    <Button size="xs" variant="secondary" tone="destructive" onClick={() => handleToggleActive(u)}>
Deactivate
</Button>
                  </>
                )}
              </div>
            </div>
          ))}
        </Card>
      </Section>

      {pendingUsers.length > 0 && (
        <Section title={`Pending approval (${pendingUsers.length})`}>
          <Card>
            {pendingUsers.map((u, i) => (
              <div key={u.id}>
                {i > 0 && <Divider />}
                <div style={styles.row}>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div style={styles.name}>
                      {u.first_name}
                      {u.username ? ` (@${u.username})` : ''}
                    </div>
                    <div style={styles.meta}>ID: {u.telegram_id}</div>
                  </div>
                  <Badge tone="muted">Pending</Badge>
                  <Button size="xs" variant="secondary" onClick={() => handleToggleActive(u)}>
Approve
</Button>
                  <Button size="xs" variant="secondary" tone="destructive" onClick={() => handleDenyUser(u)}>
Deny
</Button>
                </div>
              </div>
            ))}
          </Card>
        </Section>
      )}

      {deactivatedUsers.length > 0 && (
        <Section title={`Deactivated (${deactivatedUsers.length})`}>
          <Card>
            {deactivatedUsers.map((u, i) => (
              <div key={u.id}>
                {i > 0 && <Divider />}
                <div style={styles.row}>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div style={styles.name}>
                      {u.first_name}
                      {u.username ? ` (@${u.username})` : ''}
                    </div>
                    <div style={styles.meta}>
                      ID: {u.telegram_id} · Balance: {u.balance.toFixed(2)} €
                    </div>
                  </div>
                  {u.is_admin && <Badge>Admin</Badge>}
                  <Button size="xs" variant="secondary" onClick={() => handleToggleActive(u)}>
Reactivate
</Button>
                  <Button size="xs" variant="secondary" tone="destructive" onClick={() => handleDeleteUser(u)}>
Delete
</Button>
                </div>
              </div>
            ))}
          </Card>
        </Section>
      )}

      <Section>
        <Button block tone="destructive" onClick={handleDeactivateAll}>
          Deactivate All Users
        </Button>
      </Section>
    </div>
  );
}
