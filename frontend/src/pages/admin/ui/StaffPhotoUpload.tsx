import { ImageUpload } from "../../../shared/ui/ImageUpload";
export const StaffPhotoUpload = ({
  staffId,
  staffName,
  currentPhotoUrl,
  onUploaded,
}: {
  staffId: number;
  staffName: string;
  currentPhotoUrl?: string | null;
  onUploaded?: (url: string | null) => void;
}) => (
  <ImageUpload
    label={`Фотография сотрудника: ${staffName}`}
    currentUrl={currentPhotoUrl}
    endpoint={`/admin/staff/${staffId}/photo`}
    onSaved={onUploaded}
  />
);
