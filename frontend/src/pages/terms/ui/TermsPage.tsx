import { Container, Typography, Link } from "@mui/material";
import { Link as RouterLink } from "react-router-dom";
import { Header } from "../../../widgets/header/ui/Header";

export const TermsPage = () => <>
  <Header />
  <Container component="main" maxWidth="md" sx={{ py: 5 }}>
    <Typography component="h1" variant="h4" gutterBottom>Условия использования BluePulse</Typography>
    <Typography component="p" sx={{ mb: 2 }}>BluePulse позволяет просматривать услуги и расписание спортивного центра, создавать аккаунт и управлять своими записями. Указывайте достоверные данные и не передавайте пароль другим людям.</Typography>
    <Typography component="p" sx={{ mb: 2 }}>Запись подтверждается после сохранения сервером и доступна только при наличии свободных мест. До начала занятия клиент может отменить свою запись. Администратор может отменить занятие; связанные записи в этом случае отменяются автоматически.</Typography>
    <Typography component="p" sx={{ mb: 2 }}>Имя, электронная почта и необязательный телефон используются для работы аккаунта и записей. Сотрудники центра получают доступ к данным в пределах своих полномочий. Изменить личные данные и пароль можно в настройках профиля.</Typography>
    <Typography component="p" sx={{ mb: 2 }}>Условия оплаты, возврата средств и оказания спортивных услуг согласовываются непосредственно с центром. Онлайн-оплата в BluePulse не предусмотрена. Не используйте приложение для передачи чужих данных или нарушения работы сервиса.</Typography>
    <Typography component="p" sx={{ mb: 2 }}>При регистрации вы подтверждаете ознакомление с этими условиями.</Typography>
    <Link component={RouterLink} to="/register">Вернуться к регистрации</Link>
  </Container>
</>;
