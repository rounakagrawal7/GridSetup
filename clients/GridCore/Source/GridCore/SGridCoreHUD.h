#pragma once

#include "CoreMinimal.h"
#include "Input/Reply.h"
#include "UObject/WeakObjectPtrTemplates.h"
#include "Widgets/DeclarativeSyntaxSupport.h"
#include "Widgets/SCompoundWidget.h"

class AGridCoreGameMode;
class SBox;
class SEditableTextBox;
class SGridCoreMinimap;
class SScrollBox;
class STextBlock;
class SWebBrowser;
class SWidget;

class SGridCoreHUD : public SCompoundWidget
{
public:
	SLATE_BEGIN_ARGS(SGridCoreHUD)
		: _GameMode(nullptr)
	{}
		SLATE_ARGUMENT(AGridCoreGameMode*, GameMode)
	SLATE_END_ARGS()

	void Construct(const FArguments& InArgs);

	void SetConnectionStatus(const FString& Text, bool bOnline);
	void SetCoreStatus(const FString& Text);
	void SetChatLog(const FString& Text);
	void SetError(const FString& Text);
	void SetVoiceEnabled(bool bEnabled);
	void SetDeckVisible(bool bVisible);
	void SetNavInfo(const FString& Zone, const FString& Subtitle, const FString& Mode, const FString& Coords, bool bCinematic);
	void TryDeckLogin(const FString& InPairCode);
	void LoadDeckURL(const FString& Url);

	virtual bool SupportsKeyboardFocus() const override { return true; }
	virtual FReply OnKeyDown(const FGeometry& MyGeometry, const FKeyEvent& InKeyEvent) override;
	virtual FReply OnKeyUp(const FGeometry& MyGeometry, const FKeyEvent& InKeyEvent) override;
	virtual FReply OnMouseButtonDown(const FGeometry& MyGeometry, const FPointerEvent& MouseEvent) override;
	virtual FReply OnMouseButtonUp(const FGeometry& MyGeometry, const FPointerEvent& MouseEvent) override;
	virtual FReply OnMouseMove(const FGeometry& MyGeometry, const FPointerEvent& MouseEvent) override;
	virtual FReply OnMouseWheel(const FGeometry& MyGeometry, const FPointerEvent& MouseEvent) override;

private:
	FReply OnConnectClicked();
	FReply OnSendClicked();
	void OnCommandCommitted(const FText& Text, ETextCommit::Type CommitType);
	FReply OnVoiceClicked();
	FReply OnDeckClicked();
	FReply OnCloseDeckClicked();
	void OnWebLoadCompleted();
	void ExecuteDeckLogin();

	TWeakObjectPtr<AGridCoreGameMode> GameMode;

	TSharedPtr<FSlateBrush> PanelBrush;
	TSharedPtr<FSlateBrush> PanelDarkBrush;
	TSharedPtr<FSlateBrush> CardBrush;
	TSharedPtr<FSlateBrush> ButtonBrush;
	TSharedPtr<FSlateBrush> ButtonPrimaryBrush;

	TSharedPtr<STextBlock> ConnectionText;
	TSharedPtr<STextBlock> CoreStatusText;
	TSharedPtr<STextBlock> ChatText;
	TSharedPtr<STextBlock> ErrorText;
	TSharedPtr<STextBlock> VoiceButtonText;
	TSharedPtr<STextBlock> DeckButtonText;
	TSharedPtr<STextBlock> ZoneText;
	TSharedPtr<STextBlock> SubtitleText;
	TSharedPtr<STextBlock> ModeText;
	TSharedPtr<STextBlock> CoordsText;
	TSharedPtr<SEditableTextBox> HostInput;
	TSharedPtr<SEditableTextBox> CredentialInput;
	TSharedPtr<SEditableTextBox> CommandInput;
	TSharedPtr<SScrollBox> ChatScroll;
	TSharedPtr<SBox> DeckContainer;
	TSharedPtr<SBox> MinimapBox;
	TSharedPtr<SGridCoreMinimap> MinimapWidget;
	TSharedPtr<SWebBrowser> WebBrowserWidget;

	FString PendingPairCode;
	bool bDeckLoginAttempted = false;
	bool bDeckVisible = false;
	bool bWebLoaded = false;
	bool bLooking = false;
	float LookSensitivity = 0.16f;
};
