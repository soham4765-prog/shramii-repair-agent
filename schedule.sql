SELECT t.name AS technician, v.day, v.slot, c.name AS customer, v.status
FROM final_schedule v JOIN technicians t ON t.id=v.technician
JOIN customers c ON c.id=v.customer
WHERE v.day = (now() AT TIME ZONE 'Asia/Kolkata')::date + 1
ORDER BY t.name,v.slot;
